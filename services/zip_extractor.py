import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
import shutil
import subprocess
import zipfile

executor = ThreadPoolExecutor(max_workers=5)


def is_safe_path(basedir: str, path: str) -> bool:
    real_base = os.path.realpath(os.path.abspath(basedir))
    resolved_path = os.path.realpath(os.path.abspath(os.path.join(real_base, path)))
    try:
        return os.path.commonpath([real_base, resolved_path]) == real_base
    except ValueError:
        return False


def extract_sync(zip_path: str, extract_to: str) -> list[str]:
    extracted_files = []
    os.makedirs(extract_to, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zip_ref:
        for member in zip_ref.namelist():
            if not is_safe_path(extract_to, member):
                continue  # Prevent directory traversal attacks
            zip_ref.extract(member, extract_to)
            extracted_files.append(os.path.join(extract_to, member))
    return extracted_files


def merge_parts_sync(part_paths: list[str], output_zip_path: str):
    os.makedirs(os.path.dirname(output_zip_path) or ".", exist_ok=True)
    chunk_size = 4 * 1024 * 1024  # 4 MB
    with open(output_zip_path, "wb") as out_f:
        for part in part_paths:
            with open(part, "rb") as in_f:
                while True:
                    chunk = in_f.read(chunk_size)
                    if not chunk:
                        break
                    out_f.write(chunk)


def _find_7z_binary() -> str | None:
    for cmd in ("7z", "7zz", "7za"):
        found = shutil.which(cmd)
        if found:
            return found
    return None


def extract_split_sync(
    split_kind: str,
    part_paths: list[str],
    extract_to: str,
    merged_zip_path: str,
) -> list[str]:
    os.makedirs(extract_to, exist_ok=True)

    if split_kind == "numeric_split":
        merge_parts_sync(part_paths, merged_zip_path)
        for part in part_paths:
            try:
                os.remove(part)
            except OSError:
                pass
        if zipfile.is_zipfile(merged_zip_path):
            return extract_sync(merged_zip_path, extract_to)

        seven_zip = _find_7z_binary()
        if seven_zip:
            res = subprocess.run(
                [seven_zip, "x", merged_zip_path, f"-o{extract_to}", "-p", "-y"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
            )
            if res.returncode == 0:
                return [os.path.join(r, f) for r, _, fs in os.walk(extract_to) for f in fs]
            raise RuntimeError(res.stderr.strip() or res.stdout.strip() or "Failed to extract merged archive.")

        raise ValueError("Merged file is not a valid ZIP archive (check that all parts were sent in full).")

    if split_kind == "z_split":
        main_zip = next((p for p in reversed(part_paths) if p.lower().endswith(".zip")), None)
        if not main_zip:
            raise ValueError("Missing the final `.zip` volume for this `.z01` split archive.")

        seven_zip = _find_7z_binary()
        if not seven_zip:
            raise RuntimeError(
                "`.z01` + `.zip` multi-volume archives require `7z` on the server. "
                "Please split using `.zip.001`, `.zip.002` format or install `p7zip` on your host."
            )
        res = subprocess.run(
            [seven_zip, "x", main_zip, f"-o{extract_to}", "-p", "-y"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or res.stdout.strip() or "7z extraction failed.")
        return [os.path.join(r, f) for r, _, fs in os.walk(extract_to) for f in fs]

    raise ValueError(f"Unsupported split archive format: {split_kind}")


async def extract_zip(zip_path: str, extract_to: str):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(executor, extract_sync, zip_path, extract_to)


async def extract_split_archive(
    split_kind: str,
    part_paths: list[str],
    extract_to: str,
    merged_zip_path: str,
):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        executor,
        extract_split_sync,
        split_kind,
        part_paths,
        extract_to,
        merged_zip_path,
    )
