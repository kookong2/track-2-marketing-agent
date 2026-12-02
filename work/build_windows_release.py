"""Build the Windows x64 MSI from an explicit list of application files."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlsplit
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
PYTHON_VERSION = "3.14.10"
NODE_VERSION = "24.23.0"
PYTHON_HASH = "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159"
NODE_HASH = "7f8cb5585b380e593928948c25f94dedea987f5f5a8d51fbbf3b2a1511cc8772"
COMPONENT_NAMESPACE = uuid.UUID("85452672-7cf9-4943-95fa-a0b1de039aee")
APP_FILES = (
    "README.md", "package.json", "package-lock.json",
    "outputs/track-2-agent/README.md", "outputs/track-2-agent/preview_server.py",
    "outputs/track-2-agent/chrome_comment_input.py", "outputs/track-2-agent/chrome_comment_input.cjs",
    "outputs/track-2-agent/open-youtube1-login.cmd", "outputs/track-2-agent/draft_generator.py",
    "outputs/track-2-agent/gemini_api.py", "outputs/track-2-agent/youtube_discovery.py",
    "outputs/track-2-agent/demo_service.py",
    "outputs/track-2-agent/sayuri-marriage.json", "outputs/track-2-agent/couple-compatibility.json",
    "outputs/track-2-agent/sample-video.json", "outputs/track-2-prototype/index.html",
    "outputs/track-2-prototype/wireframe-thumbnail.png",
    "outputs/track-2-prototype/chrome-account.html",
)
DESKTOP_FILES = (
    "Track2MarketingAgent.exe", "Track2MarketingAgent.exe.config",
    "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll",
    "WebView2Loader.dll", "WebView2-LICENSE.txt", "WebView2-NOTICE.txt",
)


def checked_download(url, digest):
    downloads = DIST / "downloads"
    downloads.mkdir(exist_ok=True)
    destination = downloads / url.rsplit("/", 1)[-1]

    def valid(path):
        if not path.is_file():
            return False
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == digest

    if not valid(destination):
        pending = destination.with_suffix(".part")
        with urlopen(url, timeout=60) as response, pending.open("wb") as output:
            shutil.copyfileobj(response, output)
        if not valid(pending):
            raise ValueError(f"Vendor SHA-256 did not match for {destination.name}")
        pending.replace(destination)
    return destination


def stage_application(payload, npm):
    for name in APP_FILES:
        target = payload / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    shutil.copy2(ROOT / "installer/track2.ico", payload / "track2.ico")

    python_archive = checked_download(
        f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip", PYTHON_HASH,
    )
    python_dir = payload / "runtime/python"
    with ZipFile(python_archive) as archive:
        archive.extractall(python_dir)
    with next(python_dir.glob("python*._pth")).open("a", encoding="ascii") as site_paths:
        site_paths.write("\n..\\..\\outputs\\track-2-agent\n")

    node_archive = checked_download(
        f"https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-win-x64.zip", NODE_HASH,
    )
    node_dir = payload / "runtime/node"
    node_dir.mkdir(parents=True)
    with ZipFile(node_archive) as archive:
        for name in ("node.exe", "LICENSE"):
            (node_dir / name).write_bytes(archive.read(f"node-v{NODE_VERSION}-win-x64/{name}"))
    subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--omit=optional"],
                   cwd=payload, check=True)


def write_payload_wxs(payload, output):
    root = ET.Element("Wix", xmlns="http://wixtoolset.org/schemas/v4/wxs")
    fragment = ET.SubElement(root, "Fragment")
    dirs = ET.SubElement(fragment, "DirectoryRef", Id="INSTALLFOLDER")
    components = ET.SubElement(fragment, "ComponentGroup", Id="PayloadFiles")

    def harvest(current, directory, directory_id):
        relative = current.relative_to(payload).as_posix()
        guid = uuid.uuid5(COMPONENT_NAMESPACE, relative.casefold())
        entries = sorted(current.iterdir(), key=lambda entry: entry.name.casefold())
        component = ET.SubElement(components, "Component", Id=f"C{guid.hex}", Directory=directory_id, Guid=str(guid))
        ET.SubElement(component, "RegistryValue", Root="HKCU", Key=r"Software\Track2MarketingAgent\Installer",
                      Name=guid.hex, Type="integer", Value="1", KeyPath="yes")
        ET.SubElement(component, "RemoveFolder", Id=f"R{guid.hex}", On="uninstall")
        for file in (entry for entry in entries if entry.is_file()):
            ET.SubElement(component, "File", Source=str(file))
        for folder in (entry for entry in entries if entry.is_dir()):
            if folder.name == ".bin":
                continue
            folder_id = f"D{uuid.uuid5(COMPONENT_NAMESPACE, folder.relative_to(payload).as_posix().casefold()).hex}"
            child = ET.SubElement(directory, "Directory", Id=folder_id, Name=folder.name)
            harvest(folder, child, folder_id)

    harvest(payload, dirs, "INSTALLFOLDER")
    ET.indent(root)
    ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo-api-url", help="HTTPS endpoint for the reviewer installer")
    args = parser.parse_args()
    if args.demo_api_url:
        parts = urlsplit(args.demo_api_url)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.path != "/api/demo" or parts.query or parts.fragment):
            parser.error("--demo-api-url must be an HTTPS URL ending in /api/demo")
    npm = shutil.which("npm.cmd")
    if os.name != "nt" or not npm or not shutil.which("dotnet"):
        raise SystemExit("Build on Windows with Node.js/npm and the .NET SDK installed.")
    version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="track2-build-", dir=DIST) as scratch:
        scratch = Path(scratch)
        payload = scratch / "payload"
        stage_application(payload, npm)
        desktop = scratch / "desktop"
        subprocess.run([
            "dotnet", "build", str(ROOT / "desktop/Track2MarketingAgent.csproj"), "-c", "Release", "--nologo",
            "-o", str(desktop), f"-p:Version={version}",
        ], check=True)
        for name in DESKTOP_FILES:
            shutil.copy2(desktop / name, payload / name)
        if args.demo_api_url:
            (payload / "demo-api-url.txt").write_text(args.demo_api_url + "\n", encoding="utf-8")
        manifest = scratch / "Payload.wxs"
        write_payload_wxs(payload, manifest)
        subprocess.run([
            "dotnet", "build", str(ROOT / "installer/Track2.wixproj"), "-c", "Release", "--nologo", "-clp:ErrorsOnly;Summary",
            f"-p:PayloadDir={payload}", f"-p:PayloadWxs={manifest}", f"-p:AppVersion={version}",
            f"-p:OutputName=Track2MarketingAgent-{version}-win-x64", f"-p:OutputPath={DIST}",
        ], check=True)


if __name__ == "__main__":
    main()
