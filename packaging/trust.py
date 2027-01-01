"""PyInstaller runtime hook for both binaries on machines without a CA file."""

import os
import ssl
import sys

# Keep explicit OpenSSL configuration, native stores and certificate directories.
# On a clean Mac the build-time Python installation's cert.pem may not exist.
bundle = os.path.join(sys._MEIPASS, "cacert.pem")
if sys.platform == "darwin" or not ssl.get_default_verify_paths().cafile:
    os.environ.setdefault("SSL_CERT_FILE", bundle)

# Print only non-sensitive diagnostics for the explicit live smoke test.
if os.environ.get("MESSY_DATA_TLS_DIAGNOSTICS") == "1" and sys.stdout is not None:
    print(ssl.OPENSSL_VERSION, "bundled CA file:", ssl.get_default_verify_paths().cafile == bundle,
          "trusted CAs:", ssl.create_default_context().cert_store_stats()["x509_ca"], flush=True)
