import argparse
import os
import re
import sys
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import ListFlowable, ListItem, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle


HEADING_RE = re.compile(r"^(#{1,3})\s+(.*)$")
BULLET_RE = re.compile(r"^([*-])\s+(.*)$")
ORDERED_RE = re.compile(r"^(\d+)\.\s+(.*)$")
CODE_FENCE_RE = re.compile(r"^```(.*)$")
TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?[-]+:?(\s*\|\s*:?-+:?\s*)+\|?\s*$")


def _is_blank(line):
	return not line.strip()


def _normalize_paragraph_lines(lines):
	parts = []
	for line in lines:
		text = line.strip()
		if not text:
			continue
		parts.append(text)
	return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _flush_paragraph(buffer, parsed_content):
	text = _normalize_paragraph_lines(buffer)
	if text:
		parsed_content.append({"type": "paragraph", "text": text})
	buffer.clear()


def _flush_list(items_buffer, list_type, parsed_content):
	if items_buffer:
		parsed_content.append({
			"type": "list",
			"ordered": list_type == "ordered",
			"items": list(items_buffer),
		})
	items_buffer.clear()


def _flush_list_stack(list_stack, parsed_content):
	list_stack.clear()


def _parse_list_item(line):
	match = re.match(r"^(\s*)([-*]|\d+[.])\s+(.*)$", line)
	if not match:
		return None
	indent_width = len(match.group(1).expandtabs(4))
	marker = match.group(2)
	text = match.group(3).strip()
	return {
		"indent": indent_width,
		"type": "ordered" if marker.endswith(".") else "unordered",
		"marker": marker,
		"text": text,
	}


def _create_list_block(indent, ordered, parent_item=None):
	return {
		"indent": indent,
		"ordered": ordered,
		"items": [],
		"parent_item": parent_item,
	}


def _split_table_row(line):
	text = line.strip()
	if text.startswith("|"):
		text = text[1:]
	if text.endswith("|"):
		text = text[:-1]
	return [cell.strip() for cell in text.split("|")]


def _normalize_table_row(cells, width):
	row = [cell.strip() for cell in cells]
	if len(row) < width:
		row.extend([""] * (width - len(row)))
	elif len(row) > width:
		row = row[:width]
	return row


def _is_table_separator(line):
	return bool(TABLE_SEPARATOR_RE.match(line.strip()))


def _collect_table(lines, start_index):
	headers = _split_table_row(lines[start_index])
	separator_index = start_index + 1
	rows = []

	if separator_index >= len(lines) or not _is_table_separator(lines[separator_index]):
		return None, start_index

	index = separator_index + 1
	while index < len(lines):
		line = lines[index].rstrip("\n")
		stripped = line.strip()
		if not stripped or "|" not in stripped:
			break
		if HEADING_RE.match(stripped) or BULLET_RE.match(stripped) or ORDERED_RE.match(stripped) or CODE_FENCE_RE.match(stripped):
			break
		rows.append(_split_table_row(line))
		index += 1

	width = max([len(headers)] + [len(row) for row in rows] + [1])
	headers = _normalize_table_row(headers, width)
	rows = [_normalize_table_row(row, width) for row in rows]
	return {"type": "table", "headers": headers, "rows": rows}, index - 1


def _table_cell_paragraph(text, style):
	content = escape(text).replace("\n", "<br/>")
	return Paragraph(content or "&nbsp;", style)


def _estimate_table_column_widths(headers, rows, available_width):
	padding_x = max(4.0, min(8.0, available_width * 0.015))
	body_font = "Helvetica"
	header_font = "Helvetica-Bold"
	font_size = 9
	min_col_width = 36.0

	column_widths = []
	for column_index, header in enumerate(headers):
		line_widths = [stringWidth(part, header_font, font_size) for part in (header.splitlines() or [header or ""])]
		content_width = max(line_widths) if line_widths else 0.0
		for row in rows:
			cell = row[column_index] if column_index < len(row) else ""
			cell_lines = cell.splitlines() or [cell or ""]
			cell_width = max(stringWidth(part, body_font, font_size) for part in cell_lines)
			content_width = max(content_width, cell_width)
		column_widths.append(max(min_col_width, content_width + (padding_x * 2)))

	total_width = sum(column_widths)
	if total_width > available_width and total_width > 0:
		content_total = sum(max(width - (padding_x * 2), min_col_width - (padding_x * 2)) for width in column_widths)
		target_content_width = max(available_width - (padding_x * 2 * len(column_widths)), min_col_width * len(column_widths) * 0.75)
		scale = target_content_width / max(content_total, 1)
		column_widths = [max(min_col_width, (width - (padding_x * 2)) * scale + (padding_x * 2)) for width in column_widths]

	remaining_width = available_width - sum(column_widths)
	if remaining_width > 0 and column_widths:
		share = remaining_width / len(column_widths)
		column_widths = [width + share for width in column_widths]

	return column_widths, padding_x


def render_table(table_block, available_width):
	headers = table_block.get("headers", [])
	rows = table_block.get("rows", [])
	if not headers:
		return Spacer(1, 0)

	styles = getSampleStyleSheet()
	header_style = ParagraphStyle(
		"CustomTableHeader",
		parent=styles["BodyText"],
		fontName="Helvetica-Bold",
		fontSize=9,
		leading=11,
		textColor=colors.HexColor("#1f2937"),
		spaceBefore=0,
		spaceAfter=0,
	)
	body_style = ParagraphStyle(
		"CustomTableBody",
		parent=styles["BodyText"],
		fontName="Helvetica",
		fontSize=9,
		leading=11,
		textColor=colors.HexColor("#111827"),
		spaceBefore=0,
		spaceAfter=0,
	)

	col_widths, padding_x = _estimate_table_column_widths(headers, rows, available_width)
	table_data = [[_table_cell_paragraph(cell, header_style) for cell in headers]]
	for row in rows:
		table_data.append([_table_cell_paragraph(cell, body_style) for cell in row])

	table = Table(
		table_data,
		colWidths=col_widths,
		repeatRows=1,
		hAlign="LEFT",
	)
	table.setStyle(TableStyle([
		("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5e7eb")),
		("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#111827")),
		("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
		("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#94a3b8")),
		("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
		("VALIGN", (0, 0), (-1, -1), "TOP"),
		("TOPPADDING", (0, 0), (-1, -1), 4),
		("BOTTOMPADDING", (0, 0), (-1, -1), 4),
		("LEFTPADDING", (0, 0), (-1, -1), padding_x),
		("RIGHTPADDING", (0, 0), (-1, -1), padding_x),
		("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
		("SPACEBEFORE", (0, 0), (-1, -1), 6),
		("SPACEAFTER", (0, 0), (-1, -1), 8),
	]))
	return table


def parse_markdown_lines(lines):
	parsed_content = []
	paragraph_buffer = []
	list_stack = []
	in_code_block = False
	code_lines = []
	line_list = list(lines)
	index = 0

	while index < len(line_list):
		line = line_list[index].rstrip("\n")
		code_fence_match = CODE_FENCE_RE.match(line.strip())

		if in_code_block:
			if code_fence_match:
				parsed_content.append({"type": "code", "text": "\n".join(code_lines)})
				code_lines = []
				in_code_block = False
			else:
				code_lines.append(line)
			index += 1
			continue

		if code_fence_match:
			_flush_paragraph(paragraph_buffer, parsed_content)
			_flush_list_stack(list_stack, parsed_content)
			in_code_block = True
			code_lines = []
			index += 1
			continue

		stripped = line.strip()
		if not stripped:
			_flush_paragraph(paragraph_buffer, parsed_content)
			_flush_list_stack(list_stack, parsed_content)
			index += 1
			continue

		if "|" in stripped and index + 1 < len(line_list) and _is_table_separator(line_list[index + 1]):
			_flush_paragraph(paragraph_buffer, parsed_content)
			_flush_list_stack(list_stack, parsed_content)
			table_block, table_end_index = _collect_table(line_list, index)
			if table_block:
				parsed_content.append(table_block)
				index = table_end_index + 1
				continue

		heading_match = HEADING_RE.match(stripped)
		if heading_match:
			_flush_paragraph(paragraph_buffer, parsed_content)
			_flush_list_stack(list_stack, parsed_content)
			level = len(heading_match.group(1))
			text = heading_match.group(2).strip()
			if text:
				parsed_content.append({"type": "heading", "level": level, "text": text})
			index += 1
			continue

		list_item = _parse_list_item(line)
		if list_item:
			_flush_paragraph(paragraph_buffer, parsed_content)
			if not list_stack:
				block = _create_list_block(list_item["indent"], False)
				parsed_content.append({"type": "list", "ordered": False, "items": block["items"]})
				list_stack.append(block)
			else:
				while list_stack and list_item["indent"] < list_stack[-1]["indent"]:
					list_stack.pop()
				if not list_stack:
					block = _create_list_block(list_item["indent"], False)
					parsed_content.append({"type": "list", "ordered": False, "items": block["items"]})
					list_stack.append(block)
			list_stack[-1]["items"].append({
				"indent": list_item["indent"],
				"ordered": list_item["type"] == "ordered",
				"marker": list_item["marker"],
				"text": list_item["text"],
				"display": line.strip(),
			})
			index += 1
			continue

		if list_stack:
			_flush_list_stack(list_stack, parsed_content)

		paragraph_buffer.append(line)
		index += 1

	_flush_paragraph(paragraph_buffer, parsed_content)
	_flush_list_stack(list_stack, parsed_content)

	if in_code_block:
		parsed_content.append({"type": "code", "text": "\n".join(code_lines)})

	return parsed_content


def parse_markdown(md_text):
	return parse_markdown_lines(md_text.splitlines())


def render_heading(text, level):
	styles = getSampleStyleSheet()
	if level == 1:
		style = ParagraphStyle(
			"CustomHeading1",
			parent=styles["Heading1"],
			fontName="Helvetica-Bold",
			fontSize=20,
			leading=24,
			spaceBefore=10,
			spaceAfter=8,
			textColor=colors.HexColor("#111111"),
		)
	elif level == 2:
		style = ParagraphStyle(
			"CustomHeading2",
			parent=styles["Heading2"],
			fontName="Helvetica-Bold",
			fontSize=15,
			leading=19,
			spaceBefore=8,
			spaceAfter=6,
			textColor=colors.HexColor("#1a1a1a"),
		)
	else:
		style = ParagraphStyle(
			"CustomHeading3",
			parent=styles["Heading3"],
			fontName="Helvetica-Bold",
			fontSize=12,
			leading=15,
			spaceBefore=6,
			spaceAfter=4,
			textColor=colors.HexColor("#222222"),
		)
	return Paragraph(escape(text), style)


def render_paragraph(text):
	styles = getSampleStyleSheet()
	style = ParagraphStyle(
		"CustomBody",
		parent=styles["BodyText"],
		fontName="Helvetica",
		fontSize=10.5,
		leading=14,
		spaceBefore=0,
		spaceAfter=6,
		alignment=TA_LEFT,
		textColor=colors.HexColor("#222222"),
	)
	return Paragraph(escape(text), style)


def render_list(items, ordered=False):
	styles = getSampleStyleSheet()
	list_style = ParagraphStyle(
		"CustomList",
		parent=styles["BodyText"],
		fontName="Helvetica",
		fontSize=10.5,
		leading=14,
		leftIndent=0,
		rightIndent=0,
		spaceBefore=0,
		spaceAfter=0,
	)
	flowables = []
	for index, item in enumerate(items, start=1):
		if not isinstance(item, dict):
			continue
		text = item.get("display", item.get("text", "")).strip()
		if not text:
			continue
		indent = int(item.get("indent", 0))
		item_style = ParagraphStyle(
			f"CustomListItem{index}",
			parent=list_style,
			leftIndent=12 + (indent * 2.5),
			firstLineIndent=0,
			spaceBefore=0,
			spaceAfter=2,
		)
		flowables.append(Paragraph(escape(text), item_style))

	if not flowables:
		return Spacer(1, 0)
	return flowables


def render_code_block(code):
	styles = getSampleStyleSheet()
	style = ParagraphStyle(
		"CustomCode",
		parent=styles["Code"],
		fontName="Courier",
		fontSize=9,
		leading=11,
		leftIndent=6,
		rightIndent=6,
		firstLineIndent=0,
		spaceBefore=6,
		spaceAfter=8,
		backColor=colors.HexColor("#f2f2f2"),
		borderPadding=6,
		borderWidth=0.5,
		borderColor=colors.HexColor("#d0d0d0"),
		borderRadius=2,
	)
	return Preformatted(code.rstrip("\n"), style)


def build_pdf(parsed_content, output_path):
	if not parsed_content:
		raise ValueError("Markdown file is empty")

	doc = SimpleDocTemplate(
		output_path,
		pagesize=A4,
		leftMargin=18 * mm,
		rightMargin=18 * mm,
		topMargin=18 * mm,
		bottomMargin=18 * mm,
	)

	story = []
	for block in parsed_content:
		block_type = block.get("type")
		if block_type == "heading":
			if block.get("level", 3) == 2 and block.get("text", "").strip().lower() == "table of contents":
				story.append(Spacer(1, 2))
			story.append(render_heading(block.get("text", ""), int(block.get("level", 3))))
		elif block_type == "paragraph":
			story.append(render_paragraph(block.get("text", "")))
		elif block_type == "list":
			story.extend(render_list(block.get("items", []), ordered=bool(block.get("ordered", False))))
		elif block_type == "code":
			story.append(render_code_block(block.get("text", "")))
		elif block_type == "table":
			story.append(render_table(block, doc.width))
		story.append(Spacer(1, 3 if block_type not in {"table", "code"} else 7))

	doc.build(story)
	return output_path


def convert_markdown_to_pdf(md_path):
	if not os.path.isfile(md_path):
		raise FileNotFoundError(f"❌ File not found: '{md_path}'\n\nHint: Place your Markdown file in this folder and name it 'input.md', or pass the file name as an argument.\nExample: python markdown_to_pdf.py my_notes.md")
	if not md_path.lower().endswith(".md"):
		raise ValueError(f"❌ '{md_path}' is not a Markdown file.\n\nHint: Make sure your file has a .md extension.\nExample: input.md or my_notes.md")

	parsed_content = []
	with open(md_path, "r", encoding="utf-8") as source:
		parsed_content = parse_markdown_lines(source)

	if not parsed_content:
		raise ValueError("❌ The Markdown file appears to be empty.\n\nCheck that the file contains content and is in valid Markdown format.")

	output_path = os.path.join(os.path.dirname(md_path), "output.pdf")
	return build_pdf(parsed_content, output_path)


def main(argv=None):
	parser = argparse.ArgumentParser(description="Convert Markdown to PDF")
	parser.add_argument("md_path", nargs="?", default="input.md", help="Path to the Markdown file")
	args = parser.parse_args(argv)

	try:
		output_path = convert_markdown_to_pdf(args.md_path)
		print(output_path)
		return 0
	except Exception as exc:
		print(f"Error: {exc}", file=sys.stderr)
		return 1


if __name__ == "__main__":
	raise SystemExit(main())