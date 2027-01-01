"""Generate inventory byte streams, including malformed encodings and ambiguous roots."""

from __future__ import annotations

import itertools
import json
from functools import partial
from random import Random
from typing import Any


def _delivery(payload: bytes, broken: bytes | None = None):
    if broken is not None:
        yield "damaged", broken
        yield "retry", payload
    else:
        yield "sample", payload


def _spdx(case: str, rng: Random):
    a, b = "SPDXRef-App", "SPDXRef-Lib"
    doc_id = "SPDXRef-DOCUMENT"
    product, library = rng.sample([str(i) for i in range(1, 100)], 2)
    duplicate = case.endswith("-duplicate-root")
    ambiguous = duplicate or case.endswith("-multi-root") or case == "spdx2-unnamed-root"
    pairs = [(a, product), (a if duplicate else b, library)]
    rng.shuffle(pairs)
    doc: dict[str, Any]
    if case.startswith("spdx2-"):
        links = [{"spdxElementId": a, "relationshipType": "DESCRIBED_BY", "relatedSpdxElement": doc_id}]
        if duplicate:
            links.append(
                {"spdxElementId": doc_id, "relationshipType": "DESCRIBES", "relatedSpdxElement": a}
            )
        else:
            # A package's own DESCRIBES link cannot select a root for the document.
            source = doc_id if ambiguous else a
            links.append(
                {"spdxElementId": source, "relationshipType": "DESCRIBES", "relatedSpdxElement": b}
            )
        rng.shuffle(links)
        doc = {
            "spdxVersion": rng.choice(("SPDX-2.2", "SPDX-2.3")),
            "SPDXID": doc_id,
            "relationships": links,
            "packages": [{"SPDXID": ref, "name": "sensor", "versionInfo": v} for ref, v in pairs],
        }
    else:
        graph: list[dict[str, Any]] = [
            {"type": "software_Package", "spdxId": ref, "name": "sensor", "software_packageVersion": v}
            for ref, v in pairs
        ]
        roots: list[Any] = ["file", {"@id": a}]
        graph.append({"type": "software_File", "spdxId": "file", "name": "unit.bin"})
        if case in ("spdx3-bound-sbom", "spdx3-multi-root"):
            roots = ["selected"]
            selected = [a, b] if ambiguous else [a]
            rng.shuffle(selected)
            graph.append({"type": "software_Sbom", "spdxId": "selected", "rootElement": selected})
            graph.append({"type": "software_Sbom", "spdxId": "other", "rootElement": [b]})
        graph.append({"type": "SpdxDocument", "spdxId": doc_id, "rootElement": roots})
        rng.shuffle(graph)
        doc = {"@graph": graph}
    if case == "spdx2-unnamed-root":
        del doc["packages"][0]["name"]
    broken = None
    if case == "spdx2-wrong-packages":
        broken = json.dumps(
            dict(doc, packages=rng.choice((None, doc["packages"][0], "missing")))
        ).encode()
    yield from _delivery(json.dumps(doc).encode(), broken)


def _embedded(case: str, rng: Random):
    """Move complete package definitions into SPDX references without changing the real inventory."""
    app, lib, sbom, vendor = [f"https://example.org/{s}" for s in ("app", "lib", "bom", "vendor")]
    version, dep = rng.sample([str(i) for i in range(1, 100)], 2)
    package: dict[str, Any] = {
        "type": "software_Package",
        "creationInfo": "_:ci",
        "name": "Hub",
        "spdxId": app,
        "software_packageVersion": version,
    }
    library = dict(package, name="Lib", spdxId=lib, software_packageVersion=dep)
    wrapper: dict[str, Any] = {
        "type": "software_Sbom",
        "spdxId": sbom,
        "creationInfo": "_:ci",
        "rootElement": [app],
        "element": [app, lib],
    }
    graph: list[dict[str, Any]] = [
        {
            "type": "CreationInfo",
            "@id": "_:ci",
            "specVersion": "3.0.1",
            "created": "2026-01-01T00:00:00Z",
            "createdBy": [vendor],
        },
        {"type": "Organization", "spdxId": vendor, "creationInfo": "_:ci", "name": "Test supplier"},
        wrapper,
        package,
        library,
    ]
    if case in ("root", "repeat", "conflict", "multi"):
        graph.remove(package)
        wrapper["rootElement"] = [package]
        if case in ("repeat", "conflict"):
            wrapper["element"][0] = dict(package)
        if case == "conflict":
            wrapper["element"][0]["software_packageVersion"] = "extra"
        if case == "multi":
            wrapper["rootElement"].append(lib)
    elif case == "member":
        graph.remove(library)
        wrapper["element"][1] = library
    elif case == "link":
        graph.remove(library)
        graph.append(
            {
                "type": "Relationship",
                "spdxId": "https://example.org/edge",
                "creationInfo": "_:ci",
                "relationshipType": "dependsOn",
                "from": app,
                "to": [library],
            }
        )
    elif case == "wrapper":
        graph.remove(wrapper)
        graph.append(
            {
                "type": "SpdxDocument",
                "spdxId": "https://example.org/doc",
                "creationInfo": "_:ci",
                "profileConformance": ["core", "software"],
                "element": [sbom],
                "rootElement": [wrapper],
            }
        )
    elif case == "no-app-id":
        del package["spdxId"]
    elif case == "dangling":
        graph.remove(package)
    elif case == "no-lib-id":
        del library["spdxId"]
    elif case == "padded":
        wrapper["rootElement"] = [f" {app} "]
    rng.shuffle(graph)
    doc = {"@context": "https://spdx.org/rdf/3.0.1/spdx-context.jsonld", "@graph": graph}
    yield "sample", json.dumps(doc).encode()


def _conflicting_links(kind: str, rng: Random):
    """Merged exports can reuse a package or file ID. Neither row owns the combined metadata."""
    graph: list[dict[str, Any]] = [
        {"type": "SpdxDocument", "spdxId": "doc", "rootElement": ["chosen"]},
        {
            "type": "software_Sbom",
            "spdxId": "other",
            "rootElement": ["lib"],
            "software_sbomType": ["design"],
        },
        {
            "type": "software_Sbom",
            "spdxId": "chosen",
            "rootElement": ["app"],
            "software_sbomType": ["build"],
        },
    ]
    for ref, name, version in (("app", "Hub", "1"), ("lib", "Library", "9")):
        graph.append(
            {
                "type": "software_Package",
                "name": name,
                "spdxId": ref,
                "software_packageVersion": version,
            }
        )
        target = {
            "type": "software_File",
            "spdxId": "same" if kind == "file" else f"file-{ref}",
            "name": f"{name}.bin",
        }
        graph.append(
            {
                "type": "Relationship",
                "relationshipType": "hasDistributionArtifact",
                "from": ref,
                "to": [target],
            }
        )
    if kind == "package":
        graph.append(
            {
                "type": "software_Package",
                "spdxId": "lib",
                "name": "Sensor",
                "software_packageVersion": "7",
            }
        )
    rng.shuffle(graph)
    for label, nodes in (("sample", graph), ("reversed", graph[::-1])):
        yield label, json.dumps({"@graph": nodes}).encode()


def _cdx(case: str, rng: Random):
    n = 21 if case == "cdx-depth-limit" else rng.randint(3, 12)
    versions = [f"{rng.randrange(9)}.{i}" for i in range(n)]
    name = rng.choice(("sensor", "café", "meter-🌡"))
    rows: list[dict[str, Any]] = [
        {"type": "library", "name": name, "version": v, "bom-ref": f"item-{i}"}
        for i, v in enumerate(versions)
    ]
    rng.shuffle(rows)
    root: dict[str, Any] = {"name": "hub", "version": str(rng.randrange(10, 99))}
    doc = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "metadata": {"component": root},
        "components": rows,
    }
    broken = None
    if case == "cdx-unnamed-group":
        rows[0]["components"] = [{"bom-ref": rng.choice(("", " ", "group")), "components": rows[1:]}]
        del rows[1:]
    elif case == "cdx-unnamed-product":
        root.clear()
        root["components"] = rows[:]
        rows.clear()
    elif case == "cdx-depth-limit":
        for first, second in itertools.pairwise(rows):
            first["components"] = [second]
        leaf = rows[-1]
        del rows[1:]
        leaf["components"] = [{"name": "beyond-limit"}]
        broken = json.dumps(doc).encode()
        del leaf["components"]
    raw = json.dumps(doc, ensure_ascii=rng.choice((True, False))).encode()
    if case == "cdx-wrong-components":
        target = rng.choice((doc, root, rows[0]))
        target["components"] = rng.choice((None, rows[-1], "missing"))
        broken = json.dumps(doc).encode()
    elif case == "cdx-duplicate-field":
        member = rng.choice((b'"components":[]', rb'"compon\u0065nts":[]'))
        broken = (
            b"{" + member + b"," + raw[1:] if rng.getrandbits(1) else raw[:-1] + b"," + member + b"}"
        )
    elif case == "cdx-invalid-number":
        broken = raw[:-1] + b',"extra":' + rng.choice((b"NaN", b"Infinity", b"-Infinity")) + b"}"
    if case == "cdx-utf16":
        encoding, mark = rng.choice([("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff")])
        encoded = mark + raw.decode().encode(encoding)
        yield from _delivery(encoded, encoded[:-1])
    else:
        yield from _delivery(b"\xef\xbb\xbf \r\n" + raw, broken)


def cases():
    names = (
        "spdx2-inverse",
        "spdx2-multi-root",
        "spdx2-duplicate-root",
        "spdx2-unnamed-root",
        "spdx2-wrong-packages",
        "spdx3-duplicate-root",
        "spdx3-document",
        "spdx3-bound-sbom",
        "spdx3-multi-root",
        "cdx-same-name",
        "cdx-unnamed-group",
        "cdx-unnamed-product",
        "cdx-depth-limit",
        "cdx-duplicate-field",
        "cdx-invalid-number",
        "cdx-wrong-components",
        "cdx-utf16",
    )
    checks = {name: partial(_spdx if name.startswith("spdx") else _cdx, name) for name in names}
    for item in (
        "dangling",
        "root",
        "member",
        "link",
        "wrapper",
        "repeat",
        "conflict",
        "multi",
        "no-app-id",
        "no-lib-id",
        "padded",
    ):
        checks[f"spdx3-inline-{item}"] = partial(_embedded, item)
    for kind in ("file", "package"):
        checks[f"spdx3-duplicate-{kind}"] = partial(_conflicting_links, kind)
    return checks
