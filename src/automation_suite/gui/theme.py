"""Light and dark theme definitions and ttk styling for the GUI shell."""

from __future__ import annotations

from dataclasses import dataclass
from tkinter import ttk


@dataclass(frozen=True)
class ThemePalette:
    name: str
    bg: str
    surface: str
    surface_alt: str
    sidebar_bg: str
    sidebar_active: str
    accent: str
    accent_hover: str
    accent_fg: str
    text: str
    text_muted: str
    border: str
    success: str
    warning: str
    danger: str


LIGHT_THEME = ThemePalette(
    name="light",
    bg="#F5F7FA",
    surface="#FFFFFF",
    surface_alt="#EEF2F6",
    sidebar_bg="#1E293B",
    sidebar_active="#334155",
    accent="#2563EB",
    accent_hover="#1D4ED8",
    accent_fg="#FFFFFF",
    text="#0F172A",
    text_muted="#475569",
    border="#CBD5E1",
    success="#16A34A",
    warning="#D97706",
    danger="#DC2626",
)

DARK_THEME = ThemePalette(
    name="dark",
    bg="#0F172A",
    surface="#1E293B",
    surface_alt="#334155",
    sidebar_bg="#090E1A",
    sidebar_active="#1E293B",
    accent="#3B82F6",
    accent_hover="#60A5FA",
    accent_fg="#FFFFFF",
    text="#F1F5F9",
    text_muted="#94A3B8",
    border="#334155",
    success="#22C55E",
    warning="#F59E0B",
    danger="#EF4444",
)

THEMES: dict[str, ThemePalette] = {
    "light": LIGHT_THEME,
    "dark": DARK_THEME,
}


class ThemeManager:
    """Applies consistent ttk styles and palette colors across the application."""

    def __init__(self, initial_theme: str = "light") -> None:
        self.current_name = initial_theme if initial_theme in THEMES else "light"

    @property
    def palette(self) -> ThemePalette:
        return THEMES[self.current_name]

    def set_theme(self, name: str, style: ttk.Style | None = None) -> ThemePalette:
        self.current_name = name if name in THEMES else "light"
        if style is not None:
            self.apply(style)
        return self.palette

    def toggle(self, style: ttk.Style | None = None) -> ThemePalette:
        next_name = "dark" if self.current_name == "light" else "light"
        return self.set_theme(next_name, style)

    def apply(self, style: ttk.Style) -> None:
        p = self.palette
        if "clam" in style.theme_names():
            style.theme_use("clam")

        style.configure(".", background=p.bg, foreground=p.text, font=("TkDefaultFont", 11))
        style.configure("App.TFrame", background=p.bg)
        style.configure("Card.TFrame", background=p.surface, relief="solid", borderwidth=1)
        style.configure("SurfaceAlt.TFrame", background=p.surface_alt)
        style.configure("StatusBar.TFrame", background=p.surface_alt)

        style.configure("TLabel", background=p.bg, foreground=p.text)
        style.configure("Heading.TLabel", background=p.bg, foreground=p.text, font=("TkDefaultFont", 18, "bold"))
        style.configure("Subheading.TLabel", background=p.bg, foreground=p.text_muted, font=("TkDefaultFont", 11))
        style.configure("Card.TLabel", background=p.surface, foreground=p.text)
        style.configure("CardTitle.TLabel", background=p.surface, foreground=p.text, font=("TkDefaultFont", 12, "bold"))
        style.configure("CardMuted.TLabel", background=p.surface, foreground=p.text_muted, font=("TkDefaultFont", 10))
        style.configure("StatValue.TLabel", background=p.surface, foreground=p.accent, font=("TkDefaultFont", 22, "bold"))
        style.configure("Status.TLabel", background=p.surface_alt, foreground=p.text_muted, font=("TkDefaultFont", 10))

        style.configure(
            "Primary.TButton",
            background=p.accent,
            foreground=p.accent_fg,
            borderwidth=0,
            padding=(12, 6),
            font=("TkDefaultFont", 10, "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[("active", p.accent_hover), ("disabled", p.border)],
            foreground=[("disabled", p.text_muted)],
        )

        style.configure(
            "Secondary.TButton",
            background=p.surface_alt,
            foreground=p.text,
            borderwidth=1,
            padding=(10, 6),
        )
        style.map(
            "Secondary.TButton",
            background=[("active", p.border)],
        )

        style.configure(
            "Treeview",
            background=p.surface,
            fieldbackground=p.surface,
            foreground=p.text,
            rowheight=26,
            borderwidth=0,
        )
        style.configure(
            "Treeview.Heading",
            background=p.surface_alt,
            foreground=p.text,
            font=("TkDefaultFont", 10, "bold"),
        )
        style.map("Treeview", background=[("selected", p.accent)], foreground=[("selected", p.accent_fg)])

        style.configure(
            "Horizontal.TProgressbar",
            troughcolor=p.surface_alt,
            background=p.accent,
            borderwidth=0,
            thickness=8,
        )
