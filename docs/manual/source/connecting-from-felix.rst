.. index:: Felix

Connecting from Felix
========================

On the **Memories** or **Glossaries** page, you'll find a list of memories/glossaries available from memories serves, each of which has an associated connection string:

.. image:: _static/memserves_mem_connstring.png
            :alt: Memory Serves memory connection string

Copy the connection string of the desired TM/glossary, then from the Felix **File** menu, select **Connect...**, and paste in that connection string. The server memory/glossary should behave just like a local one, except that you don't need to save it (the server takes care of that automatically).

You can replace the address in the connection string with the server computer's name (for example ``http://tmserver:8765/api/v1/memories/1``). Memory Serves answers to its IP addresses, ``localhost`` and its computer name (also as ``<name>.local``); for any other name, such as a DNS alias, an administrator must first add it under **Allowed host names** on the :ref:`preferences` page.
