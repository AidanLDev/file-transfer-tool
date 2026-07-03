"""Modal dialog for browsing (and creating) folders on the Pi over SFTP."""

import posixpath
import stat
import threading
import tkinter as tk
from tkinter import simpledialog, ttk

import transfer as transfer_mod
from config import Settings

POLL_INTERVAL_MS = 100


class RemoteFolderDialog(tk.Toplevel):
    """Browse the Pi's folders and pick one. Result is in .selected_path (None if cancelled)."""

    def __init__(self, parent: tk.Misc, settings: Settings, initial_path: str = "/"):
        super().__init__(parent)
        self.title(f"Browse {settings.ssh_target}")
        self.geometry("420x420")
        self.transient(parent)
        self.grab_set()

        self.settings = settings
        self.initial_path = initial_path
        self.selected_path: str | None = None
        self.ready = False
        self._client = None
        self._sftp = None
        self._connect_error: Exception | None = None

        main = ttk.Frame(self, padding=10)
        main.pack(fill=tk.BOTH, expand=True)

        self.tree = ttk.Treeview(main, show="tree", selectmode="browse")
        scrollbar = ttk.Scrollbar(main, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.LEFT, fill=tk.Y)
        self.tree.bind("<<TreeviewOpen>>", self._on_open)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        bottom = ttk.Frame(self, padding=(10, 0, 10, 10))
        bottom.pack(fill=tk.X)

        self.status_var = tk.StringVar(value=f"Connecting to {settings.ssh_target}...")
        ttk.Label(bottom, textvariable=self.status_var, anchor=tk.W).pack(fill=tk.X, pady=(0, 6))

        button_row = ttk.Frame(bottom)
        button_row.pack(fill=tk.X)
        self.new_folder_button = ttk.Button(
            button_row, text="New Folder...", command=self._new_folder, state=tk.DISABLED
        )
        self.new_folder_button.pack(side=tk.LEFT)
        ttk.Button(button_row, text="Cancel", command=self._close).pack(side=tk.RIGHT)
        self.select_button = ttk.Button(
            button_row, text="Select", command=self._confirm, state=tk.DISABLED
        )
        self.select_button.pack(side=tk.RIGHT, padx=(0, 8))

        self.protocol("WM_DELETE_WINDOW", self._close)
        self._start_connect()

    # --- Connection (in a worker thread so the dialog stays responsive) ---

    def _start_connect(self, password: str | None = None):
        self._connect_error = None
        self._thread = threading.Thread(
            target=self._connect_worker, args=(password,), daemon=True
        )
        self._thread.start()
        self.after(POLL_INTERVAL_MS, self._check_connected)

    def _connect_worker(self, password: str | None):
        try:
            self._client = transfer_mod.connect(
                self.settings.pi_host, self.settings.pi_port, self.settings.pi_user, password
            )
        except Exception as exc:
            self._connect_error = exc

    def _check_connected(self):
        if self._thread.is_alive():
            self.after(POLL_INTERVAL_MS, self._check_connected)
            return
        if isinstance(self._connect_error, transfer_mod.AuthenticationRequired):
            password = simpledialog.askstring(
                "SSH Password",
                f"Key authentication failed.\nPassword for {self.settings.ssh_target}:",
                show="*",
                parent=self,
            )
            if password:
                self._start_connect(password)
            else:
                self._close()
            return
        if self._connect_error is not None:
            self.status_var.set(f"Connection failed: {self._connect_error}")
            return

        self._sftp = self._client.open_sftp()
        self._build_tree()
        self.ready = True
        self.new_folder_button.config(state=tk.NORMAL)
        self.select_button.config(state=tk.NORMAL)

    # --- Tree handling (iid of every node is its full remote path) ---

    def _build_tree(self):
        self.tree.insert("", tk.END, iid="/", text="/", open=True)
        self._load_children("/")
        self._expand_to(self.initial_path)

    def _dummy_iid(self, path: str) -> str:
        return f"{path}::dummy"

    def _insert_dir(self, parent_path: str, name: str) -> str:
        path = posixpath.join(parent_path, name)
        self.tree.insert(parent_path, tk.END, iid=path, text=name)
        # Dummy child so the expand arrow shows; replaced with real entries on open.
        self.tree.insert(path, tk.END, iid=self._dummy_iid(path), text="...")
        return path

    def _load_children(self, path: str):
        try:
            entries = self._sftp.listdir_attr(path)
        except OSError as exc:
            self.status_var.set(f"Cannot read {path}: {exc}")
            return
        dirs = sorted(
            (e.filename for e in entries
             if stat.S_ISDIR(e.st_mode) and not e.filename.startswith(".")),
            key=str.lower,
        )
        for name in dirs:
            self._insert_dir(path, name)
        self.status_var.set(path)

    def _ensure_loaded(self, path: str):
        children = self.tree.get_children(path)
        if children and children[0] == self._dummy_iid(path):
            self.tree.delete(children[0])
            self._load_children(path)

    def _on_open(self, _event):
        path = self.tree.focus()
        if path:
            self._ensure_loaded(path)

    def _on_select(self, _event):
        selection = self.tree.selection()
        if selection:
            self.status_var.set(selection[0])

    def _expand_to(self, path: str):
        current = "/"
        for part in (p for p in path.split("/") if p):
            candidate = posixpath.join(current, part)
            if not self.tree.exists(candidate):
                break
            self._ensure_loaded(candidate)
            self.tree.item(candidate, open=True)
            current = candidate
        self.tree.selection_set(current)
        self.tree.see(current)

    # --- Actions ---

    def _new_folder(self):
        selection = self.tree.selection()
        parent = selection[0] if selection else "/"
        name = simpledialog.askstring("New Folder", f"Create folder in {parent}:", parent=self)
        if not name:
            return
        path = posixpath.join(parent, name)
        try:
            self._sftp.mkdir(path)
        except OSError as exc:
            self.status_var.set(f"Could not create {path}: {exc}")
            return
        self._ensure_loaded(parent)
        if not self.tree.exists(path):
            self._insert_dir(parent, name)
        self.tree.item(parent, open=True)
        self.tree.selection_set(path)
        self.tree.see(path)

    def _confirm(self):
        selection = self.tree.selection()
        if selection:
            self.selected_path = selection[0]
        self._close()

    def _close(self):
        if self._sftp is not None:
            self._sftp.close()
        if self._client is not None:
            self._client.close()
        self.destroy()
