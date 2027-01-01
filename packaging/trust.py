"""Use the bundled CA file on macOS and on systems without a default CA file."""

import os
import ssl
import sys

# A Mac without Python may lack the cert.pem file used on the build machine.
# Keep any explicit SSL_CERT_FILE setting.
bundle = os.path.join(sys._MEIPASS, "cacert.pem")
if sys.platform == "darwin" or not ssl.get_default_verify_paths().cafile:
    os.environ.setdefault("SSL_CERT_FILE", bundle)

# Print only non-sensitive diagnostics for the explicit live smoke test.
if os.environ.get("MESSY_DATA_TLS_DIAGNOSTICS") == "1" and sys.stdout is not None:
    print(ssl.OPENSSL_VERSION, "bundled CA file:", ssl.get_default_verify_paths().cafile == bundle,
          "trusted CAs:", ssl.create_default_context().cert_store_stats()["x509_ca"], flush=True)
