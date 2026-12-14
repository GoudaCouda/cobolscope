"""Decode retained artifacts without using CobolScope exporters or model classes."""

import csv
import json
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile


class _PortalHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.manifests = []
        self._reading_manifest = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        for attribute in ("href", "src"):
            if attribute in attrs:
                self.links.append([tag, attribute, attrs[attribute]])
        if tag == "script" and attrs.get("id") == "cobolscope-manifest":
            assert attrs.get("type") == "application/json"
            self.manifests.append("")
            self._reading_manifest = True

    def handle_data(self, data):
        if self._reading_manifest:
            self.manifests[-1] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self._reading_manifest = False


def _workbook(path: Path) -> dict:
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rel_attr = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    with ZipFile(path) as archive:
        assert len(set(archive.namelist())) == len(archive.namelist())
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        relations = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {rel.attrib["Id"]: rel.attrib["Target"] for rel in relations}
        sheets = workbook.findall("s:sheets/s:sheet", ns)
        result = {}
        for sheet in sheets:
            target = targets[sheet.attrib[rel_attr]]
            part = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
            document = ElementTree.fromstring(archive.read(part))
            cells = []
            for cell in document.findall("s:sheetData/s:row/s:c", ns):
                text = "".join(node.text or "" for node in cell.findall(".//s:t", ns))
                value = cell.findtext("s:v", namespaces=ns)
                cells.append([cell.attrib["r"], cell.get("t", "n"), text if value is None else value])
            name = sheet.attrib["name"]
            assert name not in result
            result[name] = cells
        return result


def facts(path: Path) -> dict:
    """Retain CSV columns and rows, workbook cells, graph JSON or portal payload and links."""
    match path.suffix.lower():
        case ".csv":
            with path.open(encoding="utf-8", newline="") as stream:
                return {"rows": list(csv.reader(stream))}
        case ".xlsx":
            return {"sheets": _workbook(path)}
        case ".json":
            return {"json": json.loads(path.read_text(encoding="utf-8"))}
        case ".html":
            parser = _PortalHTML()
            parser.feed(path.read_text(encoding="utf-8"))
            parser.close()
            assert len(parser.manifests) == 1
            return {"manifest": json.loads(parser.manifests[0]), "links": parser.links}
        case _:
            raise ValueError(f"Unsupported oracle artifact: {path}")


def verify(case: dict, observed: dict) -> None:
    """Compare complete reviewed facts, including collection multiplicity and order."""
    assert json.dumps(observed, sort_keys=True) == json.dumps(case, sort_keys=True)
