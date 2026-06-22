# PDF to Markdown Converter

A small pair of Python scripts for converting between PDF and Markdown.

## Files

- `pdf_to_markdown.py` converts `input.pdf` to `output.md`
- `markdown_to_pdf.py` converts `input.md` to `output.pdf`

## Requirements

- Python 3.10+
- [PyMuPDF](https://pymupdf.readthedocs.io/) for PDF to Markdown
- [ReportLab](https://www.reportlab.com/dev/docs/) for Markdown to PDF

Install the dependencies:

```bash
pip install pymupdf reportlab
```

## Usage

Place the script and your source file in the same folder, then run the matching script.

### PDF to Markdown

Default behavior:

- Input: `input.pdf`
- Output: `output.md`

Run:

```bash
python pdf_to_markdown.py
```

To use a different PDF file:

```bash
python pdf_to_markdown.py my_document.pdf
```

### Markdown to PDF

Default behavior:

- Input: `input.md`
- Output: `output.pdf`

Run:

```bash
python markdown_to_pdf.py
```

To use a different Markdown file:

```bash
python markdown_to_pdf.py my_notes.md
```

## Notes

- The scripts process files in the current folder by default.
- Output files are written to the same folder as the input file.
- The converters are optimized for structured documents, but complex layouts may still need manual review.

## Workflow Example

1. Copy your PDF into the project folder and rename it to `input.pdf`.
2. Run `python pdf_to_markdown.py`.
3. Edit the generated `output.md` if needed.
4. Rename your Markdown file to `input.md`.
5. Run `python markdown_to_pdf.py`.
6. Use the generated `output.pdf`.

## License

Add your preferred license here before publishing to GitHub.
