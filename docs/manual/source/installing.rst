.. index:: installing, upgrading, installer

Installing and Upgrading
==========================

Memory Serves 3 runs on Windows. It comes as one installer, ``MemoryServes-Setup-<version>.exe``.

Installing
-------------

Download ``MemoryServes-Setup-<version>.exe`` and ``SHA256SUMS.txt`` from the project's Releases page.

The installer is **not code-signed**, so Windows SmartScreen may say it "protected your PC". Check the download first: in PowerShell, run ``Get-FileHash .\MemoryServes-Setup-<version>.exe`` and compare the hash with the line in ``SHA256SUMS.txt``. If they match, choose **More info** and then **Run anyway**.

The installer needs administrator rights. It puts the program in ``Program Files`` and offers two options, both on by default:

**Start Memory Serves when I sign in to Windows**
	Adds a shortcut to the common Startup folder. Memory Serves then starts quietly, with its icon in the system tray, and doesn't open the browser. If two people sign in to the same computer, the second copy finds the first one running and exits.

**Allow Felix on other computers to connect**
	Adds a Windows Firewall rule named "Memory Serves": inbound, TCP port 8765, **Private networks only**. Without it, only Felix on the same computer can connect.

	The rule covers neither Public nor Domain networks, and Windows marks a network as Public until you say otherwise. If the computer is on a Public or Domain network, other computers can't connect until you either set the network to Private (Windows Settings, Network & internet, the network's properties) or allow Memory Serves when the Windows Firewall prompt appears the first time it runs. Allowing it at the prompt opens the program on Public networks too, so do that only on a network you trust.

	If you start the server on another port (``memoryserves-cli serve --port <n>``), the rule doesn't match it, and you need to add your own. In an administrator Command Prompt::

		netsh advfirewall firewall add rule name="Memory Serves (port n)" dir=in action=allow protocol=TCP localport=<n> profile=private

If Memory Serves is running, the installer and the uninstaller close **every** running copy first, for all signed-in users: Memory Serves 3 is asked to quit the way its tray icon's **Quit** does, and anything that does not exit is ended. A running 2.1.3 can't be asked, so it is ended too. If a copy can't be ended, the installer or uninstaller stops with an error and changes nothing; quit Memory Serves yourself and run it again. Save your work in the web pages first.

The uninstaller removes the "Memory Serves" firewall rule, and the startup shortcut with the program. It **never deletes your data**.

The program has two executables: ``memoryserves.exe``, the tray application that the Start menu runs, and ``memoryserves-cli.exe``, a command-line tool (``serve``, ``import-legacy``, ``reset-admin``, ``export``). Run ``memoryserves-cli.exe --help`` in the installation folder to see its options.

.. index:: data folder, logs

Where things are
-------------------

Your data, and the log, are kept apart from the program, so an upgrade or an uninstall never touches them:

- Memories, glossaries and users: ``C:\ProgramData\Memory Serves 3\data\memoryserves.db``
- Log: ``C:\ProgramData\Memory Serves 3\logs\memoryserves.log``

The folder is called "Memory Serves 3", not "MemoryServes" as in 2.x, so that Memory Serves 3 never creates or changes 2.x's folders (see `Going back to 2.1.3`_).

Every account that can sign in to this computer can read and change the files in ``C:\ProgramData\Memory Serves 3\data`` and ``logs``: the installer lets all local users modify them, so that the server works for whoever starts it. That includes the database with the users' password hashes, so run Memory Serves on a computer whose local accounts you trust.

The **Preferences** page shows the data folder in use; it can't be changed there. To use another folder, start the server with ``--data-folder`` (for example ``memoryserves.exe --data-folder "D:\TM\data"``, or ``memoryserves-cli serve --data-folder "D:\TM\data"``). The log then goes to a ``logs`` folder next to the custom data folder (for ``D:\TM\data``, ``D:\TM\logs``). The installer sets up permissions only for the default folders under ``C:\ProgramData``, so a custom data folder and its ``logs`` folder must be writable by the account that runs the server. Back up the data folder by copying ``memoryserves.db`` while Memory Serves isn't running, or use an export (:doc:`exporting`).

The server also keeps compiled copies of its web page templates in ``%LOCALAPPDATA%\Memory Serves 3`` of the account that runs it. They can be deleted at any time; they are rebuilt when needed.

.. index:: upgrade, 2.1.3, import

Upgrading from Memory Serves 2.1.3
--------------------------------------

Run the new installer over 2.1.3 (it quits a running 2.1.3 first). It replaces 2.1.3's program files and its uninstall entry, deleting 2.1.3's own files such as ``python27.dll`` and ``library.zip`` from the program folder, and leaves its data and ``settings.cfg`` alone.

The first time Memory Serves 3 starts and finds no ``memoryserves.db``, it **imports** the 2.x data: memories, glossaries, records, users and the log, with their passwords and preferences. It looks for the 2.x files (``data.pk`` or ``data.db``) in the data folder, then in ``C:\ProgramData\MemoryServes\data``, then in ``%LOCALAPPDATA%\MemoryServes\data``, and uses the first folder that has them. A banner on the home page says what was imported. **The 2.x files are not changed.**

If the import fails, Memory Serves starts without a store, says so on every page, and keeps the reason in the log. Fix the cause (see the log), then use **Retry import** on the page.

Things to know:

- **Custom data folder.** With a custom ``--data-folder``, the first start still imports 2.x data from ``C:\ProgramData\MemoryServes\data`` or ``%LOCALAPPDATA%\MemoryServes\data`` if the custom folder has none.
- **Running as a service, or as another account.** The importer looks in the ``%LOCALAPPDATA%`` of the account that runs the server. If the server runs as a Windows service, or under another user than the one who used 2.1.3, it won't find 2.x data kept in someone's ``%LOCALAPPDATA%``. Import it by hand instead, once, with the server stopped::

	memoryserves-cli import-legacy "C:\path\to\the\2.x\data\folder" --db "C:\ProgramData\Memory Serves 3\data\memoryserves.db"

- **Reverse proxy.** "Retry import" and "Import 2.x data" are allowed from the computer the server runs on, without a login, because that is where 2.x kept its data. A reverse proxy running on the same computer makes every request look as though it came from there. If you put Memory Serves behind one, **block** ``/admin/importlegacy`` in the proxy (or don't use a proxy until the import is done).
- **Permissions.** The 2.x permissions are kept as they were. 2.1.3 gave every user type every privilege unless you changed that, so after the upgrade anonymous visitors ("anon") may have Site Admin, which lets anyone who can reach the server administer it. The import summary and a warning on every page say so; review the permissions as described in :ref:`permissions`.
- **Memory Importer and Clear Users.** 2.1.3's two extra programs are not in 3.0. Upload files from the web page, or use ``memoryserves-cli reset-admin`` to set the admin password. (:doc:`memory-importer`)
- **Felix.** Felix 3.1 or later is needed to connect to Memory Serves 3 (:doc:`connecting-from-felix`). Older Felix versions get a clear "gone" message.

.. index:: rollback, downgrade

Going back to 2.1.3
----------------------

Uninstall Memory Serves 3, then install 2.1.3 again.

- **Program files.** Memory Serves 3 took over 2.1.3's uninstall entry, so uninstalling it also removes what was left of the 2.1.3 installation: in ``%LOCALAPPDATA%\MemoryServes`` of the account that installed 2.1.3, its ``media`` folder, the files its installer put in ``modules`` (the ``modules\*.pyo`` files 2.1.3 compiled while it ran are not removed, so that folder stays), its licence files (``MITLicense.txt``, ``MITLicenseJ.txt``) and ``msversion.txt``. Installing 2.1.3 again puts them back.
- **settings.cfg.** 2.1.3's ``settings.cfg`` is kept for the Windows account that runs the uninstaller (another account's copy, such as that of the account that installed 2.1.3 if it is a different one, is removed). Installing 2.1.3 again replaces it with its default anyway, so before you reinstall 2.1.3, copy ``%LOCALAPPDATA%\MemoryServes\settings.cfg`` somewhere safe, and copy it back afterwards.
- **2.x data.** Memory Serves 3 only read the 2.x data files (``data.pk`` or ``data.db``, and ``prefs.pickle``), and never creates 2.x's ``C:\ProgramData\MemoryServes`` or ``%LOCALAPPDATA%\MemoryServes`` folders, so 2.1.3 finds its data where it left it, as it was before the upgrade. **Edits made while 3.0 was running are not in it.** Export what you want to keep first (:doc:`exporting`) and upload it into 2.1.3 afterwards.
- **3.0's data.** The uninstaller leaves ``C:\ProgramData\Memory Serves 3`` (the 3.0 database and log) and each account's ``%LOCALAPPDATA%\Memory Serves 3`` (compiled templates). 2.1.3 doesn't use them; delete them by hand when you no longer need them.

.. index:: record, edit, replace

.. _editing-onto-another-record:

Editing a record so that it matches another
----------------------------------------------

Memory Serves keeps one record for each source and translation pair in a memory. If you edit a record in the web interface so that its source and translation are the same as those of another record in that memory, the record you edited is kept and **the other record is deleted**. This is the same as in 2.x. It needs only the privilege to update records, not the privilege to delete them. Adding a record that already exists updates the existing one instead of creating a duplicate.
