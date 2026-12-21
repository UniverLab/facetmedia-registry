# pdf-ops sources

| Source | Maintainer | Licence | Taken |
| --- | --- | --- | --- |
| https://pikepdf.readthedocs.io/ | Martin McGrath and contributors | MPL-2.0 | PDF open/merge/split/save with `Pdf.new`, `pages.extend`/`append`, `save(linearize=True, recompress_flate=True)`, `add_blank_page`, and page overlay via `add_overlay`. |
| https://github.com/pypdfium2-team/pypdfium2 | pypdfium2 contributors | Apache-2.0 | PDF rendering via `PdfDocument`, `page.render(scale=dpi/72)`, `to_pil()`. |
| https://python-pillow.org/ | Jeffrey A. Clark and contributors | MIT-CMU | Image validation and dimension reading via `PIL.Image`. |
| https://github.com/RapidAI/RapidOCR | RapidAI contributors | Apache-2.0 | Local word-box OCR via `RapidOCR()(image, return_word_box=True)`; invisible text placed from the returned quads. |
| https://onnxruntime.ai/ | Microsoft and contributors | MIT | CPU inference runtime behind the local OCR model. |
