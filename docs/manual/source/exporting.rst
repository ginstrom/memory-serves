.. index:: export, Memory Serves Exporter

Exporting memories
====================

Any memory or glossary can be exported as a Felix XML file or a TMX file, and an administrator can export everything at once. This is built into Memory Serves.

.. note::

   The separate **Memory Serves Exporter** tool that came with Memory Serves 2.x is no longer needed and is not part of Memory Serves 3. Everything it did, and more, is now a download from Memory Serves itself. Use the web download, the API or the command line described below instead.

From the web interface
------------------------

Click **Download** (Felix XML) or **TMX...** (TMX) next to a memory or glossary on the "memories" or "glossaries" page, or the same links on its "view" page. For TMX, if the memory has no source and target languages set, Memory Serves asks you to choose them before it makes the file.

An administrator also sees **Download everything (ZIP)** at the bottom of the "memories" and "glossaries" pages. It downloads one ZIP file holding a Felix XML file for every memory and glossary (memories end in ``.ftm`` and glossaries in ``.fgloss``). If two have the same name, the later one's ID is added to its file name.

From a program
----------------

The API needs the ``tm_read`` privilege to export a memory, and ``site_admin`` for the ZIP::

    GET /api/v1/memories/<id>/export?format=felix
    GET /api/v1/memories/<id>/export?format=tmx
    GET /api/v1/export/all.zip

Send ``Authorization: Bearer <token>`` if you are not anonymous. TMX export through the API needs the memory to have its source and target languages set; otherwise the answer is ``409 languages_required``. The API reference (``docs/api/v1.md``) has the details.

From the command line
-----------------------

The server's command-line tool reads the data file directly, so it works while the server is stopped::

    memoryserves-cli export 3 --format felix --out Printer.ftm
    memoryserves-cli export 3 --format tmx --source-lang JA --target-lang EN-US --out Printer.tmx
    memoryserves-cli export all --format felix --out everything.zip

``--db <path>`` names the data file (default: ``memoryserves.db`` in the Memory Serves data folder). If ``--out`` is a folder, the file is written there under its usual name. ``--source-lang`` and ``--target-lang`` are only for TMX and default to the memory's own languages.

Special characters
--------------------

XML cannot hold lone surrogate characters (which damaged 2.x data sometimes contains), the null character (U+0000) or the characters U+FFFE and U+FFFF. The export joins a surrogate pair into the character it stands for and replaces anything else of these with the replacement character (U+FFFD), so that the file can always be opened; the server log gets a warning naming the memory and record. Control characters (such as character 1) are written as text like ``&#1;``, the way Felix itself saves them. A file name that Windows reserves (``CON``, ``NUL``, ``COM1`` and so on) gets an underscore in front.
