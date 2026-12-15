"""Word, Excel and PowerPoint files: read them, and make or add to them (task 616).

The formats are Office Open XML (``.docx``, ``.xlsx`` and ``.xlsm``,
``.pptx``). A file is read into text for the model; a new file is made from
a small typed spec, and an edit adds to an existing file. Every write goes
through the file tools' path checks, approval gate and 24 h undo journal
(:mod:`maxd.files`), never around them.
"""
