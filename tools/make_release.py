"""
Publish an over-the-air update to GitHub Releases.

    python tools/make_release.py 1.4.0 "Speed shown on camera preview"
    python tools/make_release.py 1.4.0 "notes" --no-upload      # build + sign only (files in release/)

Steps: write backend/version.json -> build the web UI -> zip app code + UI -> sign -> upload with GitHub CLI (gh).
Needs: release_keys/update_private_key.pem (python tools/release_keys.py), Node.js, and `gh auth login` once.
"""
import argparse, base64, hashlib, json, shutil, subprocess, sys, time, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND, FRONTEND, OUT = ROOT / "backend", ROOT / "frontend", ROOT / "release"
sys.path.insert(0, str(BACKEND))
import ota_runtime as ota_rt                                    # noqa: E402
from cryptography.hazmat.primitives.serialization import load_pem_private_key  # noqa: E402


def run(cmd, cwd=None):
    print("  $", " ".join(cmd))
    r = subprocess.run(cmd, cwd=cwd, shell=(sys.platform == "win32"))
    if r.returncode: sys.exit(f"failed: {' '.join(cmd)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("version"); ap.add_argument("notes")
    ap.add_argument("--min-runtime", default=ota_rt.RUNTIME_VERSION, help="lowest exe runtime this update works with")
    ap.add_argument("--full-installer-url", default="")
    ap.add_argument("--no-upload", action="store_true"); ap.add_argument("--skip-build", action="store_true")
    a = ap.parse_args()

    key_path = ROOT / "release_keys" / "update_private_key.pem"
    if not key_path.exists(): sys.exit("No signing key. Run once:  python tools/release_keys.py")
    key = load_pem_private_key(key_path.read_bytes(), None)
    current = json.loads((BACKEND / "version.json").read_text())["version"]
    if ota_rt.vtuple(a.version) <= ota_rt.vtuple(current) and "--same" not in sys.argv:
        print(f"note: {a.version} is not newer than version.json ({current}) - installed apps on {current} won't update")

    print(f"[1/4] version {a.version}")
    (BACKEND / "version.json").write_text(json.dumps({"version": a.version}) + "\n")

    print("[2/4] building the web UI")
    if not a.skip_build:
        run(["npm", "install", "--no-audit", "--no-fund"], cwd=FRONTEND)
        run(["npm", "run", "build"], cwd=FRONTEND)
    if not (FRONTEND / "dist" / "index.html").exists(): sys.exit("frontend/dist missing - build failed?")

    print("[3/4] packaging + signing")
    shutil.rmtree(OUT, ignore_errors=True); OUT.mkdir()
    asset = f"anpr-app-{a.version}.zip"
    with zipfile.ZipFile(OUT / asset, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(BACKEND.glob("*.py")):
            if f.name not in ota_rt.RUNTIME_ONLY: z.write(f, f"backend/{f.name}")
        for f in ("version.json", "update_config.json"):
            if (BACKEND / f).exists(): z.write(BACKEND / f, f"backend/{f}")
        for f in sorted((FRONTEND / "dist").rglob("*")):
            if f.is_file(): z.write(f, f"web/{f.relative_to(FRONTEND / 'dist').as_posix()}")
    blob = (OUT / asset).read_bytes()
    manifest = dict(app_version=a.version, min_runtime=a.min_runtime, asset=asset, sha256=hashlib.sha256(blob).hexdigest(),
                    size=len(blob), notes=a.notes, published=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    manifest["signature"] = base64.b64encode(key.sign(ota_rt.canonical(manifest))).decode()
    if a.full_installer_url: manifest["full_installer_url"] = a.full_installer_url
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"  {asset}: {len(blob) / 1024:.0f} KB, sha256 {manifest['sha256'][:16]}…, signed")

    repo = json.loads((BACKEND / "update_config.json").read_text())["repo"]
    print(f"[4/4] publishing to github.com/{repo}")
    if a.no_upload:
        print(f"  skipped (--no-upload). Files are in {OUT}"); return
    if not shutil.which("gh"): sys.exit("GitHub CLI not found: install from https://cli.github.com then run `gh auth login`")
    run(["gh", "release", "create", f"v{a.version}", str(OUT / "manifest.json"), str(OUT / asset),
         "--repo", repo, "--title", f"v{a.version}", "--notes", a.notes, "--latest"])
    print(f"\nPublished v{a.version}. Installed apps see it under Settings -> Updates (or within a day automatically).")
    print("Tip: commit and push your code too:  git add -A && git commit -m \"v%s\" && git push" % a.version)


if __name__ == "__main__":
    main()
