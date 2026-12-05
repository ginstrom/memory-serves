The Admin Interface
=======================

As of version 1.3, Memory Serves has an admin interface. Use it to manage and create user accounts, view logs, and view and set preferences.

To access the Admin page, click on the <strong>Admin</strong> link on the bottom of the page, to the right of the copyright notice.

Users
---------

The Users page shows a list of user accounts. If you're logged in as an administrator, you'll see three links next to each account: View, Edit, and Delete.

If you're not logged in, or you're logged in as a non-administrator, then there will only be a "View" link next to each account. If you're logged in as a non-administrator, you can edit your own user account (e.g. setting a new password), but nobody else's. You also can't change your account type from "user" to "admin" -- an administrator account is needed to do that.

Changing an account's password or type logs that account out everywhere: its other browser sessions end, and Felix (or any other program using the API) has to log in again. The browser where you made the change stays logged in. ``memoryserves-cli reset-admin`` logs the ``admin`` account out the same way.

.. index:: permissions, privileges, anon

.. _permissions:

Permissions
-----------

On the **Permissions** page (Users, then Permissions), you can set what each user type may do: admin, user, guest, and "anon" (users who are not logged in are treated as "anon"). The privileges are Site Admin (the admin pages, users, logs and preferences), and create, read, update and delete for memories and glossaries and for records.

**Anonymous administrators after an upgrade.** Memory Serves 2.1.3 gave every user type every privilege unless you changed its permissions, and the upgrade keeps the 2.x permissions as they were. If "anon" has Site Admin, anyone who can reach the server can administer it, without logging in: add and delete users, change permissions, delete memories. While that is so, every page shows a warning to anyone with Site Admin, with a link to the Permissions page, and the import summary on the home page says so too. Unless you mean to run the server that way on a network you fully trust, clear Site Admin (and anything else you don't want anonymous visitors to have) for "anon" there.

Logs
---------

There are three types of log: the Memory Serves log, the server error log, and the server access log. If you run into an error using Memory Serves, the Memory Serves log and the server error log can provide details about what went wrong.

If you're logged in as an administrator, you can clear the Memory Serves log. The server logs are cleared each time Memory Serves is started.

.. index:: preferences

.. _preferences:

Set Preferences
----------------

**One translation per source**

	Select this option to only allow one translation per source segment. A restart of Memory Serves is required for this to take effect.

**Normalize**
	You can set three types of preferences for determining how Memory Serves calculates translation and glossary matches.

	Normalize case
		Treat upper and lower-case letters as being identical for matching purposes (case-insensitive matching).

	Normalize hiragana/katakana
		Treat Hiragana and Katakana characters as being identical for matching purposes.

	Normalize width
		Treat single-byte and double-byte characters as being identical for matching purposes.

**System Tray**
	You can also choose whether to show a Memory Serves icon in the task (system) tray.

	Show system tray
		Show the system tray icon when Memory Serves is running.

**Allowed host names**
	To protect against web pages on other sites that try to reach Memory Serves through your browser (DNS rebinding), Memory Serves answers only when it is addressed by an IP address, by ``localhost``, by this computer's name (short, like ``tmserver``, or full, like ``tmserver.example.local``, or its local network name, like ``tmserver.local``), or by the host shown in its connection strings. Anything else gets a short "Unknown host name" page (Felix gets an error). If people or Felix reach the server by another name, such as a DNS alias, add that name here, one per line. The page lists the names that are always allowed.

**Data Folder**
	The page shows the folder Memory Serves keeps its data in. To use another folder, start Memory Serves with ``--data-folder`` (see :doc:`installing`); it can't be changed on this page.
