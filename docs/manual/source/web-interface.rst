The Web Interface
===================

Memory Serves provides a Web interface. From it, you can:

- Upload, view, browse, search, and delete memories and glossaries
- View, edit, and delete translation/glossary records
- Configure Memory Serves

.. index:: add tm, add glossary

Adding Memories/Glossaries
----------------------------

From the **Memories** or **Glossaries** page, click **Upload Memory/Glossary**. From the upload page, browse to select the desired memory or glossary file, and then click **Upload**.

You can also upload a memory/glossary and merge it with an existing one. Go to the View
page for the memory/glossary in question, and click **Upload and Merge**. A record in the file
whose source and translation are already in the memory updates that record, but only if your
role has the ``rec_update`` privilege; otherwise the existing record is left as it was and the
page says how many were left.

Memory Serves 2.x had a stand-alone Memory Importer for large files. It is not part of version 3; see :doc:`memory-importer`.


.. index:: browse

Browsing Memories/Glossaries
----------------------------

From the **Memories** or **Glossaries** page, click the **Browse** link for the desired memory/glossary. This link is also on the details page for each memory/glossary.

From the browse list, you can edit, delete, and view details for records. If you edit a record so that it becomes identical to another one in the same memory, the other record is deleted; see :ref:`editing-onto-another-record`.

.. index:: search and replace

Searching and Replacing
----------------------------

From the **Memories** or **Glossaries** page, click
the **Search** link for the desired memory/glossary. This link
is also on the details page for each memory/glossary.

See :doc:`search-and-replace` for more details about search and replace in Memory Serves.

Downloading Memories/Glossaries
----------------------------------

You can download memories and glossaries in Felix or TMX format. Just go to the View page of the memory/glossary in question, and click **Download** or **Download as TMX**

Configuring Memory Serves Preferences
--------------------------------------

You can configure the preferences Memory Serves uses to calculate translation and glossary matches. See the :ref:`preferences` section of the admin interface instructions for details.

.. index:: network

Accessing the Memory Serves Server from another PC
----------------------------------------------------

On the home page, you'll find the URL for connecting to the Memory Serves server:

.. image: _static/memserves_connstring.png
    :alt: Memory Serves memory connection string

Navigate to this URL from any PC on your LAN or VPN to access Memory Serves from that computer.
