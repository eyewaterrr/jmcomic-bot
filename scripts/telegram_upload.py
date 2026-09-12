import io
import os
import tempfile
from pathlib import Path

import requests
from pypdf import PdfReader, PdfWriter


def env_required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing environment variable: {name}")
    return value


def pdf_size_mib(path: Path) -> float:
    return path.stat().st_size / 1024 / 1024


def make_writer(reader: PdfReader, start: int, end: int) -> PdfWriter:
    writer = PdfWriter()

    for page_index in range(start, end):
        writer.add_page(reader.pages[page_index])

    return writer


def measure_pages(reader: PdfReader, start: int, end: int) -> int:
    buffer = io.BytesIO()

    writer = make_writer(reader, start, end)
    writer.write(buffer)

    return buffer.tell()


def find_chunk_end(
    reader: PdfReader,
    start: int,
    limit_bytes: int,
) -> int:
    total_pages = len(reader.pages)

    low = start + 1
    high = total_pages
    best = None

    while low <= high:
        middle = (low + high) // 2
        size = measure_pages(reader, start, middle)

        if size <= limit_bytes:
            best = middle
            low = middle + 1
        else:
            high = middle - 1

    if best is None:
        raise RuntimeError(
            f"Page {start + 1} alone exceeds Telegram cloud upload limit."
        )

    return best


def split_pdf(
    pdf_path: Path,
    output_dir: Path,
    limit_bytes: int,
) -> list[Path]:
    reader = PdfReader(str(pdf_path))
    total_pages = len(reader.pages)

    ranges = []
    start = 0

    while start < total_pages:
        end = find_chunk_end(reader, start, limit_bytes)
        ranges.append((start, end))
        start = end

    result = []
    total_parts = len(ranges)

    for part_index, (start, end) in enumerate(ranges, start=1):
        output_path = output_dir / (
            f"{pdf_path.stem}"
            f".part{part_index:02d}-of-{total_parts:02d}.pdf"
        )

        writer = make_writer(reader, start, end)

        with output_path.open("wb") as f:
            writer.write(f)

        actual_size = output_path.stat().st_size

        if actual_size > limit_bytes:
            raise RuntimeError(
                f"Generated part is unexpectedly too large: "
                f"{output_path.name}"
            )

        print(
            f"Created {output_path.name}: "
            f"pages {start + 1}-{end}, "
            f"{pdf_size_mib(output_path):.2f} MiB"
        )

        result.append(output_path)

    return result


def send_document(
    api_base: str,
    token: str,
    chat_id: str,
    pdf_path: Path,
):
    url = f"{api_base.rstrip('/')}/bot{token}/sendDocument"

    print(
        f"Uploading {pdf_path.name} "
        f"({pdf_size_mib(pdf_path):.2f} MiB) "
        f"to chat {chat_id}"
    )

    # Do not use curl -F with an unescaped local filename here.
    # curl's form parser treats commas in @filename as separators for
    # multiple local files, while JM titles commonly contain commas.
    # requests builds the multipart body directly and handles such names.
    try:
        with pdf_path.open("rb") as file_obj:
            response = requests.post(
                url,
                data={"chat_id": chat_id},
                files={
                    "document": (
                        pdf_path.name,
                        file_obj,
                        "application/pdf",
                    )
                },
                timeout=(30, 600),
            )
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Telegram upload request failed for {pdf_path.name}: {exc}"
        ) from exc

    if not response.ok:
        body = response.text.strip()
        raise RuntimeError(
            f"Telegram upload failed for {pdf_path.name}: "
            f"HTTP {response.status_code}: {body[:1000]}"
        )

    print(f"Uploaded successfully: {pdf_path.name}")


def main():
    token = env_required("TELEGRAM_BOT_TOKEN")

    # Bot/Worker 触发时，优先把文件发回触发任务的 chat。
    # 手动运行 workflow 时没有 TELEGRAM_REPLY_CHAT_ID，
    # 则继续回退到仓库 Secret TELEGRAM_CHAT_ID。
    chat_id = (
        os.getenv("TELEGRAM_REPLY_CHAT_ID", "").strip()
        or env_required("TELEGRAM_CHAT_ID")
    )

    download_dir = Path(env_required("JM_DOWNLOAD_DIR"))
    mode = os.getenv("TELEGRAM_UPLOAD_MODE", "cloud").lower()

    cloud_limit_mib = int(
        os.getenv("TELEGRAM_CLOUD_LIMIT_MB", "45")
    )
    cloud_limit_bytes = cloud_limit_mib * 1024 * 1024

    pdf_dir = download_dir / "pdf"
    pdf_files = sorted(pdf_dir.glob("*.pdf"))

    if not pdf_files:
        raise RuntimeError(f"No PDF files found in {pdf_dir}")

    if mode == "cloud":
        api_base = "https://api.telegram.org"
    elif mode == "local":
        api_base = env_required("TELEGRAM_LOCAL_API_BASE")
    else:
        raise RuntimeError(
            f"Unknown TELEGRAM_UPLOAD_MODE: {mode}"
        )

    print(f"Telegram upload mode: {mode}")
    print(f"Telegram delivery chat: {chat_id}")

    for pdf_path in pdf_files:
        size = pdf_path.stat().st_size

        if mode == "local":
            send_document(api_base, token, chat_id, pdf_path)
            continue

        if size <= cloud_limit_bytes:
            send_document(api_base, token, chat_id, pdf_path)
            continue

        print(
            f"{pdf_path.name} is "
            f"{pdf_size_mib(pdf_path):.2f} MiB, "
            f"exceeding cloud threshold "
            f"{cloud_limit_mib} MiB."
        )
        print("Splitting PDF without image recompression...")

        with tempfile.TemporaryDirectory(
            prefix="jmcomic_telegram_"
        ) as temp_dir:
            parts = split_pdf(
                pdf_path,
                Path(temp_dir),
                cloud_limit_bytes,
            )

            for part in parts:
                send_document(api_base, token, chat_id, part)

    print("All Telegram uploads completed.")


if __name__ == "__main__":
    main()
