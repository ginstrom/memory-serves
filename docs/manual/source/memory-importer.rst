.. index:: Memory Importer

Memory Importer
=================

Memory Serves 2.x came with a stand-alone program called Memory Importer, for loading large translation memory (.ftm/.xml) and glossary (.fgloss/.xml) files without a time out. **Memory Serves 3 doesn't include it.**

Use the **Upload Memory/Glossary** page of the web interface instead (see :doc:`web-interface`). To bring in everything from Memory Serves 2.x at once, upgrade in place and let the first start import it (:doc:`installing`), or run ``memoryserves-cli import-legacy <folder>``.
