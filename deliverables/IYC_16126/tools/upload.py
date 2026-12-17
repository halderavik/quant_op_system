"""Upload the fixed IYC XML, quota.xls and media to a Decipher test survey."""
import sys, pathlib, httpx
sys.path.insert(0, r"C:\Users\Avik Halder\b3_dev\Quant_Sys\backend")
from app.config import get_settings
from app.services.decipher_launch import _api_base, _upload_xml, _upload_file
from app.errors import AppError

path, xml_file = sys.argv[1], sys.argv[2]
folder = pathlib.Path(r"C:\Users\Avik Halder\b3_dev\Quant_Sys\deliverables\IYC_16126")
s = get_settings(); key = s.decipher_api_key.strip(); base = _api_base(s.decipher_api_base)
with httpx.Client(timeout=120.0, headers={"x-apikey": key, "Accept": "application/json"}) as c:
    if "--xml-only" not in sys.argv:
        _upload_file(c, base, path, "quota.xls", (folder / "IYC_16126_quota_fixed.xls").read_bytes(), key)
        for f in sorted((folder / "media").iterdir()):
            _upload_file(c, base, path, f.name, f.read_bytes(), key, location="static")
        print("files ok")
    try:
        _upload_xml(c, base, path, pathlib.Path(xml_file).read_text(encoding="utf-8"), key)
        print("xml accepted")
    except Exception as e:
        print("REJECTED:", getattr(e, "message", str(e))[:3000])
