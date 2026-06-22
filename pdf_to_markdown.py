import argparse
import os
import re
import sys

import fitz


BULLET_PREFIXES = ("-", "*", "•", "‣", "◦", "▪", "▫", "–", "—")


def _normalize_text(text: str) -> str:
	return re.sub(r"\s+", " ", text).strip()


def _is_bullet_line(text: str) -> bool:
	return bool(re.match(r"^\s*([•‣◦▪▫–—\-*]|\d+[.)])\s+", text))


def _strip_bullet_prefix(text: str) -> str:
	return re.sub(r"^\s*([•‣◦▪▫–—\-*]|\d+[.)])\s+", "", text).strip()


def _table_to_markdown(rows):
	if not rows:
		return ""

	widths = max(len(row) for row in rows)
	normalized_rows = []
	for row in rows:
		cells = ["" if cell is None else _normalize_text(str(cell)) for cell in row]
		if len(cells) < widths:
			cells.extend([""] * (widths - len(cells)))
		normalized_rows.append(cells)

	header = normalized_rows[0]
	separator = ["---"] * widths
	body = normalized_rows[1:] or [["" for _ in range(widths)]]

	def render(row):
		return "| " + " | ".join(cell.replace("|", "\\|") for cell in row) + " |"

	lines = [render(header), render(separator)]
	lines.extend(render(row) for row in body)
	return "\n".join(lines)


def extract_headings_and_paragraphs(blocks):
	font_sizes = []
	for block in blocks:
		if block.get("type") != 0:
			continue
		for line in block.get("lines", []):
			for span in line.get("spans", []):
				text = span.get("text", "").strip()
				if text:
					font_sizes.append(round(float(span.get("size", 0)), 2))

	unique_sizes = sorted(set(font_sizes), reverse=True)
	largest_size = unique_sizes[0] if unique_sizes else None
	medium_size = unique_sizes[1] if len(unique_sizes) > 1 else None

	def size_matches(size, target):
		return target is not None and abs(size - target) <= 0.25

	elements = []

	for block in blocks:
		if block.get("type") != 0:
			continue

		block_lines = block.get("lines", [])
		paragraph_buffer = []
		paragraph_bbox = None

		def flush_paragraph():
			nonlocal paragraph_buffer, paragraph_bbox
			if paragraph_buffer:
				text = _normalize_text(" ".join(paragraph_buffer))
				if text:
					elements.append({
						"kind": "text",
						"bbox": paragraph_bbox,
						"markdown": text,
					})
			paragraph_buffer = []
			paragraph_bbox = None

		for line in block_lines:
			spans = line.get("spans", [])
			line_text = _normalize_text("".join(span.get("text", "") for span in spans))
			if not line_text:
				continue

			line_sizes = [float(span.get("size", 0)) for span in spans if span.get("text", "").strip()]
			line_size = max(line_sizes) if line_sizes else 0.0
			bbox = line.get("bbox") or block.get("bbox")

			if size_matches(line_size, largest_size):
				flush_paragraph()
				elements.append({
					"kind": "text",
					"bbox": bbox,
					"markdown": f"# {line_text}",
				})
				continue

			if size_matches(line_size, medium_size):
				flush_paragraph()
				elements.append({
					"kind": "text",
					"bbox": bbox,
					"markdown": f"## {line_text}",
				})
				continue

			if _is_bullet_line(line_text):
				flush_paragraph()
				elements.append({
					"kind": "text",
					"bbox": bbox,
					"markdown": f"- {_strip_bullet_prefix(line_text)}",
				})
				continue

			if not paragraph_buffer:
				paragraph_bbox = bbox
			paragraph_buffer.append(line_text)

		flush_paragraph()

	return elements


def extract_text(page):
	page_dict = page.get_text("dict")
	blocks = page_dict.get("blocks", [])
	return extract_headings_and_paragraphs(blocks)


def extract_tables(page):
	tables = []

	if not hasattr(page, "find_tables"):
		return tables

	try:
		table_finder = page.find_tables()
	except Exception:
		return tables

	for table in getattr(table_finder, "tables", []):
		bbox = getattr(table, "bbox", None)
		rows = []
		try:
			rows = table.extract() or []
		except Exception:
			rows = []

		markdown = _table_to_markdown(rows)
		if markdown:
			tables.append({
				"kind": "table",
				"bbox": bbox,
				"markdown": markdown,
			})

	return tables


def _element_sort_key(element):
	bbox = element.get("bbox") or (0, 0, 0, 0)
	return (bbox[1], bbox[0])


def convert_pdf_to_markdown(pdf_path, output_path=None):
	if not os.path.isfile(pdf_path):
		raise FileNotFoundError(f"❌ File not found: '{pdf_path}'\n\nHint: Place your PDF file in this folder and name it 'input.pdf', or pass the file name as an argument.\nExample: python pdf_to_markdown.py my_document.pdf")

	if not pdf_path.lower().endswith(".pdf"):
		raise ValueError(f"❌ '{pdf_path}' is not a PDF file.\n\nHint: Make sure your file has a .pdf extension.\nExample: input.pdf or my_document.pdf")

	markdown_parts = []

	try:
		document = fitz.open(pdf_path)
	except Exception as exc:
		raise ValueError(f"❌ Unable to open PDF: {pdf_path}\n\nThe file may be corrupted or locked. Try:\n- Making sure the PDF is not open in another program\n- Checking the file is a valid PDF") from exc

	try:
		if document.page_count == 0:
			raise ValueError("❌ The PDF file appears to be empty (no pages found).\n\nCheck that the PDF is valid and contains content.")

		for page_number in range(document.page_count):
			page = document.load_page(page_number)
			page_elements = extract_text(page)

			try:
				page_elements.extend(extract_tables(page))
			except Exception:
				pass

			page_elements.sort(key=_element_sort_key)

			page_markdown = []
			for element in page_elements:
				markdown = element.get("markdown", "").strip()
				if markdown:
					page_markdown.append(markdown)

			if page_markdown:
				if markdown_parts:
					markdown_parts.append("")
				markdown_parts.extend(page_markdown)

	finally:
		document.close()

	if output_path is None:
		output_path = os.path.join(os.path.dirname(pdf_path), "output.md")
	elif not output_path.lower().endswith(".md"):
		output_path = output_path + ".md"

	markdown_output = "\n\n".join(part for part in markdown_parts if part is not None).strip() + "\n"

	with open(output_path, "w", encoding="utf-8") as output_file:
		output_file.write(markdown_output)

	return output_path


def main(argv=None):
	parser = argparse.ArgumentParser(description="Convert a PDF file to Markdown")
	parser.add_argument("pdf_path", nargs="?", default="input.pdf", help="Path to the PDF file")
	parser.add_argument("--output", default="output.md", help="Output Markdown file path")
	args = parser.parse_args(argv)

	try:
		output_path = convert_pdf_to_markdown(args.pdf_path, args.output)
		print(output_path)
		return 0
	except Exception as exc:
		print(f"Error: {exc}", file=sys.stderr)
		return 1


if __name__ == "__main__":
	raise SystemExit(main())
