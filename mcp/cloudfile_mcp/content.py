"""Bounded text representations. Attachments are listed, never executed or opened."""
from email import policy
from email.parser import BytesParser
from pathlib import PurePosixPath



def visible_html(value):
    from bs4 import BeautifulSoup
    return BeautifulSoup(value, "html.parser").get_text(" ", strip=True)


def extract(path, data):
    extension = PurePosixPath(path).suffix.lower()
    metadata = {}
    if extension == ".eml":
        mail = BytesParser(policy=policy.default).parsebytes(data)
        metadata = {key: str(mail.get(key, "")) for key in ("Subject", "From", "To", "Date")}
        names = [part.get_filename() or "(unnamed)" for part in mail.iter_attachments()]
        part = mail.get_body(preferencelist=("plain", "html"))
        body = part.get_content() if part else ""
        if part and part.get_content_type() == "text/html":
            body = visible_html(body)
    elif extension == ".msg":
        import extract_msg
        with extract_msg.Message(data) as mail:
            metadata = {"Subject": mail.subject, "From": mail.sender, "To": mail.to,
                        "Date": str(mail.date or "")}
            names = [item.longFilename or item.shortFilename or "(unnamed)" for item in mail.attachments]
            body = mail.body or visible_html(mail.htmlBody or b"")
    elif extension in {".txt", ".md", ".csv", ".json", ".log"}:
        body = data.decode("utf-8-sig")
        names = []
    else:
        raise ValueError("Unsupported text format")
    return {"text": body[:32000], "truncated": len(body) > 32000,
            "headers": {k: str(v or "")[:512] for k, v in metadata.items()},
            "attachments": [str(n)[:256] for n in names[:100]], "attachment_count": len(names)}
