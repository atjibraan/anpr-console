"""
ONE TIME: create the signing key pair for over-the-air updates.

    python tools/release_keys.py

Creates
  release_keys/update_private_key.pem   SECRET - only on your build PC. Never commit, never share. BACK IT UP.
  backend/update_pubkey.pem             public - built into the .exe so it can check updates came from you.

If you lose the private key you can't publish updates to existing installations any more
(they'd need a full reinstall with a new key).
"""
import sys
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parent.parent
priv_path = ROOT / "release_keys" / "update_private_key.pem"
pub_path = ROOT / "backend" / "update_pubkey.pem"

if priv_path.exists() and "--force" not in sys.argv:
    sys.exit(f"A key already exists: {priv_path}\nKeep using it. (--force makes a new one, which breaks updates for existing installs.)")
key = Ed25519PrivateKey.generate()
priv_path.parent.mkdir(exist_ok=True)
priv_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
pub_path.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
print(f"private key : {priv_path}   <- keep secret, back it up (e.g. password manager / USB)")
print(f"public key  : {pub_path}    <- goes into the app")
print("Next: rebuild the app once with build_exe.bat so the installed app knows your public key.")
