"""
main.py

Browser History Analyzer -- a desktop GUI (CustomTkinter) that:
  1. Reads local browsing history from Brave, Edge, and Firefox
  2. Lets you search/sort/export that history
  3. Fetches live metadata for any selected URL: page title/description/
     favicon, resolved IP, WHOIS registration info, and SSL certificate
     details

Run with:  python3 main.py

Note: for the most complete/accurate read, close the browsers you want to
scan before loading history -- their history databases are locked while
running, so this tool works from a temporary copy.
"""

import csv
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from browser_extractors import get_all_history
from metadata_fetcher import fetch_full_metadata

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class BrowserHistoryAnalyzer(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Browser History Analyzer")
        self.geometry("1250x720")
        self.minsize(1000, 600)

        self.all_entries = []       # everything loaded from disk
        self.filtered_entries = []  # currently visible (after search)
        self.selected_entry = None
        self._sort_reverse = {}
        self.result_queue = queue.Queue()

        self._build_layout()
        self.after(150, self._poll_queue)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------
    def _build_layout(self):
        top = ctk.CTkFrame(self)
        top.pack(fill="x", padx=12, pady=12)

        self.chrome_var = tk.BooleanVar(value=True)
        self.edge_var = tk.BooleanVar(value=True)
        self.firefox_var = tk.BooleanVar(value=True)

        ctk.CTkCheckBox(top, text="Brave", variable=self.chrome_var).pack(side="left", padx=6)
        ctk.CTkCheckBox(top, text="Edge", variable=self.edge_var).pack(side="left", padx=6)
        ctk.CTkCheckBox(top, text="Firefox", variable=self.firefox_var).pack(side="left", padx=6)

        self.load_btn = ctk.CTkButton(top, text="Load History", command=self.load_history)
        self.load_btn.pack(side="left", padx=16)

        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *a: self.apply_filter())
        search_entry = ctk.CTkEntry(
            top, placeholder_text="Search title or URL...",
            textvariable=self.search_var, width=280
        )
        search_entry.pack(side="left", padx=16)

        self.export_btn = ctk.CTkButton(top, text="Export CSV", command=self.export_csv)
        self.export_btn.pack(side="right", padx=6)

        body = ctk.CTkFrame(self)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        table_frame = ctk.CTkFrame(body)
        table_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self._build_table(table_frame)

        details_frame = ctk.CTkFrame(body)
        details_frame.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self._build_details_panel(details_frame)

        self.status_var = tk.StringVar(value="Ready. Select browsers and click 'Load History'.")
        ctk.CTkLabel(self, textvariable=self.status_var, anchor="w").pack(
            fill="x", padx=16, pady=(0, 10)
        )

    def _build_table(self, parent):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview", background="#2b2b2b", foreground="white",
            fieldbackground="#2b2b2b", rowheight=26, borderwidth=0, font=("Segoe UI", 10)
        )
        style.configure(
            "Treeview.Heading", background="#1f1f1f", foreground="white",
            relief="flat", font=("Segoe UI", 10, "bold")
        )
        style.map("Treeview", background=[("selected", "#1f6aa5")])

        columns = ("title", "url", "visits", "last_visit", "source")
        headings = {"title": "Title", "url": "URL", "visits": "Visits",
                    "last_visit": "Last Visited", "source": "Browser"}
        widths = {"title": 240, "url": 300, "visits": 60, "last_visit": 150, "source": 80}

        self.tree = ttk.Treeview(parent, columns=columns, show="headings", selectmode="browse")
        for col in columns:
            self.tree.heading(col, text=headings[col], command=lambda c=col: self._sort_by(c))
            self.tree.column(col, width=widths[col], anchor="w")

        vsb = ttk.Scrollbar(parent, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewSelect>>", self._on_select)

    def _build_details_panel(self, parent):
        self.details_title = ctk.CTkLabel(
            parent, text="Select an entry to view metadata",
            font=ctk.CTkFont(size=15, weight="bold"), wraplength=380, justify="left"
        )
        self.details_title.pack(anchor="w", padx=15, pady=(15, 5))

        self.fetch_btn = ctk.CTkButton(
            parent, text="Fetch Metadata", command=self.fetch_metadata_for_selected, state="disabled"
        )
        self.fetch_btn.pack(anchor="w", padx=15, pady=5)

        self.details_box = ctk.CTkTextbox(parent, wrap="word", font=ctk.CTkFont(size=12))
        self.details_box.pack(fill="both", expand=True, padx=15, pady=(5, 15))
        self.details_box.configure(state="disabled")

    # ------------------------------------------------------------------
    # History loading
    # ------------------------------------------------------------------
    def load_history(self):
        browsers = []
        if self.chrome_var.get():
            browsers.append("Brave")
        if self.edge_var.get():
            browsers.append("Edge")
        if self.firefox_var.get():
            browsers.append("Firefox")

        if not browsers:
            messagebox.showwarning("No browser selected", "Select at least one browser.")
            return

        self.status_var.set("Loading history... (close the browser first for the most complete read)")
        self.load_btn.configure(state="disabled")
        threading.Thread(target=self._load_history_worker, args=(browsers,), daemon=True).start()

    def _load_history_worker(self, browsers):
        entries, errors = get_all_history(browsers=tuple(browsers))
        self.result_queue.put(("history_loaded", entries, errors))

    def _populate_table(self, entries):
        self.tree.delete(*self.tree.get_children())
        self.selected_entry = None
        self.fetch_btn.configure(state="disabled")
        for i, e in enumerate(entries):
            last_visit = e.get("last_visit")
            last_visit_str = last_visit.strftime("%Y-%m-%d %H:%M") if last_visit else "-"
            self.tree.insert("", "end", iid=str(i), values=(
                e.get("title") or "(no title)",
                e.get("url") or "",
                e.get("visit_count") or 0,
                last_visit_str,
                e.get("source") or "",
            ))

    # ------------------------------------------------------------------
    # Search / sort
    # ------------------------------------------------------------------
    def apply_filter(self):
        query = self.search_var.get().lower().strip()
        if not query:
            self.filtered_entries = list(self.all_entries)
        else:
            self.filtered_entries = [
                e for e in self.all_entries
                if query in (e.get("title") or "").lower() or query in (e.get("url") or "").lower()
            ]
        self._populate_table(self.filtered_entries)

    def _sort_by(self, col):
        key_map = {
            "title": lambda e: (e.get("title") or "").lower(),
            "url": lambda e: (e.get("url") or "").lower(),
            "visits": lambda e: e.get("visit_count") or 0,
            "last_visit": lambda e: e["last_visit"] or datetime.min,
            "source": lambda e: e.get("source") or "",
        }
        reverse = self._sort_reverse.get(col, False)
        self.filtered_entries.sort(key=key_map[col], reverse=reverse)
        self._sort_reverse[col] = not reverse
        self._populate_table(self.filtered_entries)

    # ------------------------------------------------------------------
    # Selection & metadata
    # ------------------------------------------------------------------
    def _on_select(self, _event):
        selection = self.tree.selection()
        if not selection:
            return
        idx = int(selection[0])
        if idx >= len(self.filtered_entries):
            return
        entry = self.filtered_entries[idx]
        self.selected_entry = entry
        self.details_title.configure(text=f"{entry.get('title') or '(no title)'}\n{entry.get('url') or ''}")
        self.fetch_btn.configure(state="normal")
        self._set_details_text("Click 'Fetch Metadata' to look up page info, IP, WHOIS, and SSL details.")

    def fetch_metadata_for_selected(self):
        if not self.selected_entry:
            return
        self.fetch_btn.configure(state="disabled")
        self._set_details_text("Fetching metadata... this hits the live site, DNS, WHOIS, and SSL handshake.")
        threading.Thread(
            target=self._fetch_metadata_worker, args=(self.selected_entry.get("url") or "",), daemon=True
        ).start()

    def _fetch_metadata_worker(self, url):
        data = fetch_full_metadata(url)
        self.result_queue.put(("metadata_fetched", data))

    def _render_metadata(self, data):
        lines = [f"Domain: {data.get('domain') or '-'}", f"IP Address: {data.get('ip') or 'Unresolved'}", ""]

        page = data.get("page") or {}
        lines.append("- Page Info -")
        lines.append(f"Title: {page.get('title') or '-'}")
        lines.append(f"Description: {page.get('description') or '-'}")
        lines.append(f"Favicon: {page.get('favicon') or '-'}")
        if page.get("error"):
            lines.append(f"(Page fetch error: {page['error']})")
        lines.append("")

        w = data.get("whois") or {}
        lines.append("- WHOIS -")
        if w.get("error"):
            lines.append(f"Error: {w['error']}")
        else:
            lines.append(f"Registrar: {w.get('registrar') or '-'}")
            lines.append(f"Created: {w.get('creation_date') or '-'}")
            lines.append(f"Expires: {w.get('expiration_date') or '-'}")
            ns = w.get("name_servers")
            if isinstance(ns, str):
                ns_text = ns
            elif ns:
                ns_text = ", ".join(str(item) for item in ns)
            else:
                ns_text = "-"
            lines.append(f"Name Servers: {ns_text}")
        lines.append("")

        s = data.get("ssl")
        lines.append("- SSL Certificate -")
        if s is None:
            lines.append("Not applicable (site not HTTPS)")
        elif s.get("error"):
            lines.append(f"Error: {s['error']}")
        else:
            issuer = s.get("issuer") or {}
            lines.append(f"Issuer: {issuer.get('organizationName') or issuer.get('commonName') or '-'}")
            lines.append(f"Valid From: {s.get('valid_from') or '-'}")
            lines.append(f"Valid To: {s.get('valid_to') or '-'}")

        self._set_details_text("\n".join(lines))

    def _set_details_text(self, text):
        self.details_box.configure(state="normal")
        self.details_box.delete("1.0", "end")
        self.details_box.insert("1.0", text)
        self.details_box.configure(state="disabled")

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------
    def export_csv(self):
        if not self.filtered_entries:
            messagebox.showinfo("Nothing to export", "Load history first.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV files", "*.csv")])
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["Title", "URL", "Visits", "Last Visited", "Browser"])
            for e in self.filtered_entries:
                last_visit_str = e["last_visit"].strftime("%Y-%m-%d %H:%M") if e["last_visit"] else ""
                writer.writerow([e["title"], e["url"], e["visit_count"], last_visit_str, e["source"]])
        messagebox.showinfo("Exported", f"Saved to {path}")

    # ------------------------------------------------------------------
    # Background thread -> UI bridge
    # ------------------------------------------------------------------
    def _poll_queue(self):
        try:
            while True:
                item = self.result_queue.get_nowait()
                kind = item[0]
                if kind == "history_loaded":
                    _, entries, errors = item
                    self.all_entries = entries
                    self.filtered_entries = list(entries)
                    self._populate_table(entries)
                    self.load_btn.configure(state="normal")
                    msg = f"Loaded {len(entries)} entries."
                    if errors:
                        msg += f" {len(errors)} note(s) below."
                        for err in errors:
                            print("Notice:", err)
                    self.status_var.set(msg)
                elif kind == "metadata_fetched":
                    _, data = item
                    self._render_metadata(data)
                    self.fetch_btn.configure(state="normal")
        except queue.Empty:
            pass
        self.after(150, self._poll_queue)


def main():
    try:
        app = BrowserHistoryAnalyzer()
    except tk.TclError as exc:
        if "DISPLAY" in str(exc) or "display" in str(exc).lower():
            print(
                "Unable to start Browser History Analyzer: no graphical display is available.\n"
                "Run this app from a desktop terminal, or set up X11 forwarding/a virtual display."
            )
            return 1
        raise

    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
