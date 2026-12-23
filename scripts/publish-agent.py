"""Sign a reviewed release locally. The API never needs the private key."""
import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("private_key", type=Path)
args = parser.parse_args()
key = args.private_key.resolve()
if key.is_relative_to(root.parent) or key.stat().st_mode & 0o077:
    parser.error("Store the private key outside the repository with mode 0600")
data = (root / "haproxy_guard_agent.py").read_bytes()
compile(data, "agent", "exec")
public = subprocess.check_output(["openssl", "pkey", "-in", str(key), "-pubout"])
pin = root / "agent-release.pem"
if pin.exists() and pin.read_bytes() != public:
    parser.error("Signing key differs from pinned release key")
signature = subprocess.check_output(["openssl", "dgst", "-sha256", "-sign", str(key)], input=data)
if not pin.exists():
    pin.write_bytes(public)
with tempfile.NamedTemporaryFile("w", dir=root, delete=False) as tmp:
    json.dump(dict(data=base64.b64encode(data).decode(),
                   signature=base64.b64encode(signature).decode()), tmp)
os.chmod(tmp.name, 0o644)
os.replace(tmp.name, root / "agent-release.json")
