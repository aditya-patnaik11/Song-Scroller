import os
import re
import sqlite3
import sys

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Line, Rectangle, RoundedRectangle
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import Screen, ScreenManager, SlideTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.slider import Slider
from kivy.uix.textinput import TextInput
from kivy.utils import platform

try:
    from android.runnable import run_on_ui_thread
    from jnius import autoclass
except ImportError:
    run_on_ui_thread = None
    autoclass = None

DEFAULT_FONT_SIZE = 18
# Set GUITAR_NOTES_STRICT_ANDROID=1 for production-only Android enforcement
STRICT_ANDROID = True

THEMES = {
    "obsidian": {
        "name": "Obsidian",
        "bg": (0.071, 0.075, 0.082, 1),          # #121315
        "surface": (0.118, 0.125, 0.137, 1),     # #1E2023
        "surface_alt": (0.165, 0.173, 0.188, 1), # #2A2C30
        "sheet": (0.094, 0.098, 0.106, 1),       # #18191B
        "border": (0.23, 0.25, 0.28, 1),
        "text": (0.925, 0.918, 0.898, 1),        # #ECEAE5
        "muted": (0.64, 0.66, 0.70, 1),
        "accent": (0.92, 0.73, 0.36, 1),        # Muted amber
        "accent_hex": "EBB95C",
        "section_hex": "8FB6D9",
        "accent_text": (0.10, 0.10, 0.11, 1),
        "play": (0.36, 0.68, 0.56, 1),          # Soft sage
        "play_text": (0.08, 0.11, 0.10, 1),
        "danger": (0.42, 0.22, 0.23, 1),
        "danger_text": (0.98, 0.84, 0.84, 1),
    },
    "amoled_ink": {
        "name": "AMOLED Ink",
        "bg": (0.02, 0.02, 0.025, 1),
        "surface": (0.08, 0.085, 0.10, 1),
        "surface_alt": (0.13, 0.14, 0.165, 1),
        "sheet": (0.04, 0.042, 0.05, 1),
        "border": (0.20, 0.22, 0.26, 1),
        "text": (0.94, 0.93, 0.90, 1),
        "muted": (0.60, 0.63, 0.68, 1),
        "accent": (0.56, 0.74, 0.95, 1),        # Soft slate-blue
        "accent_hex": "8FBDF2",
        "section_hex": "EBB95C",
        "accent_text": (0.07, 0.10, 0.14, 1),
        "play": (0.92, 0.73, 0.36, 1),
        "play_text": (0.10, 0.10, 0.11, 1),
        "danger": (0.38, 0.18, 0.20, 1),
        "danger_text": (0.98, 0.82, 0.83, 1),
    },
}

# Regex matching standard guitar chord tokens (e.g., Am, Cmaj7, F#m7, G/B, Bdim, Dsus4)
CHORD_TOKEN_RE = re.compile(
    r"^[A-G][#b]?"
    r"(?:maj|min|m|M|aug|dim|sus|add)?"
    r"(?:\d{0,2})?"
    r"(?:(?:[#b](?:5|9|11|13))|sus[24]|add[29]|maj\d|dim\d|aug)*"
    r"(?:/[A-G][#b]?)?$"
)

SECTION_RE = re.compile(
    r"^\s*(?:\[.+?\]|(?:intro|verse|pre-?chorus|chorus|bridge|outro|interlude|solo|hook|pallavi|charanam|tab)(?:\s*\d+)?\s*:?)\s*$",
    re.IGNORECASE,
)


def find_safe_mono_font():
    """Return an existing monospace .ttf path on the current OS, or None to use default."""
    candidates = [
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\cour.ttf",
        "/system/fonts/DroidSansMono.ttf",
        "/system/fonts/RobotoMono-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


MONO_FONT_PATH = find_safe_mono_font()


def _escape_markup(text):
    return text.replace("&", "&amp;").replace("[", "&bl;").replace("]", "&br;")


def _preserve_spaces(line):
    # Convert runs of spaces to non-breaking spaces so Kivy doesn't collapse chord alignment
    return line.replace(" ", "\u00A0")


def _is_chord_line(line):
    stripped = line.strip()
    if not stripped:
        return False
    tokens = stripped.split()
    chord_count = 0
    for tok in tokens:
        clean = tok.strip("()|,.-/\\")
        if not clean:
            continue
        if CHORD_TOKEN_RE.match(clean):
            chord_count += 1
        elif tok in ("|", "/", "\\", "-", "x2", "x3", "x4", "(x2)", "(x3)", "(x4)"):
            continue
    return chord_count > 0 and (chord_count / len(tokens)) >= 0.5


def format_chord_sheet(raw_text, palette):
    """Format pasted song text into styled Kivy markup like a chord sheet."""
    chord_hex = palette["accent_hex"]
    section_hex = palette["section_hex"]
    lines = raw_text.splitlines()
    out = []

    for line in lines:
        if not line.strip():
            out.append("")
            continue

        if SECTION_RE.match(line):
            esc = _escape_markup(line.strip())
            out.append(f"\n[b][color=#{section_hex}]{esc}[/color][/b]")
        elif _is_chord_line(line):
            esc = _escape_markup(_preserve_spaces(line))
            out.append(f"[b][color=#{chord_hex}]{esc}[/color][/b]")
        else:
            esc = _escape_markup(_preserve_spaces(line))
            out.append(esc)

    return "\n".join(out)


class PillButton(ButtonBehavior, Label):
    """Tonal rounded button with press feedback."""

    def __init__(
        self,
        text="",
        fill_color=(0.165, 0.173, 0.188, 1),
        border_color=(0.23, 0.25, 0.28, 1),
        text_color=(0.925, 0.918, 0.898, 1),
        radius=12,
        **kwargs,
    ):
        super().__init__(text=text, color=text_color, halign="center", valign="middle", **kwargs)
        self.fill_color = fill_color
        self.border_color = border_color
        self.radius = radius
        self._pressed = False

        with self.canvas.before:
            self._bg_color = Color(*self._effective_fill())
            self._bg_rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.radius])
            self._bd_color = Color(*self.border_color)
            self._bd_line = Line(
                rounded_rectangle=(self.x, self.y, self.width, self.height, self.radius),
                width=1,
            )

        self.bind(pos=self._update_canvas, size=self._update_canvas)

    def _effective_fill(self):
        r, g, b, a = self.fill_color
        if self._pressed:
            return (min(1.0, r * 1.18 + 0.04), min(1.0, g * 1.18 + 0.04), min(1.0, b * 1.18 + 0.04), a)
        return self.fill_color

    def _update_canvas(self, *_):
        self._bg_color.rgba = self._effective_fill()
        self._bg_rect.pos = self.pos
        self._bg_rect.size = self.size
        self._bd_color.rgba = self.border_color
        self._bd_line.rounded_rectangle = (self.x, self.y, self.width, self.height, self.radius)
        self.text_size = (self.width - 16, self.height)

    def set_palette(self, fill_color, border_color, text_color):
        self.fill_color = fill_color
        self.border_color = border_color
        self.color = text_color
        self._bd_color.rgba = border_color
        self._update_canvas()

    def on_press(self):
        self._pressed = True
        self._update_canvas()

    def on_release(self):
        self._pressed = False
        self._update_canvas()


class SongTabBox(ButtonBehavior, BoxLayout):
    """Rectangular song tab card on the homepage (title + metadata only, no preview text)."""

    def __init__(self, song_id, title, key_sig, capo, tuning, palette, **kwargs):
        super().__init__(orientation="horizontal", padding=(16, 12), spacing=10, **kwargs)
        self.song_id = song_id
        self.palette = palette
        self._pressed = False

        with self.canvas.before:
            self._bg_color = Color(*palette["surface"])
            self._bg_rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[10])
            self._bd_color = Color(*palette["border"])
            self._bd_line = Line(
                rounded_rectangle=(self.x, self.y, self.width, self.height, 10),
                width=1,
            )

        self.title_lbl = Label(
            text=title,
            bold=True,
            font_size="17sp",
            halign="left",
            valign="middle",
            color=palette["text"],
        )
        self.title_lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        meta_parts = []
        if key_sig:
            meta_parts.append(f"Key {key_sig}")
        if capo:
            meta_parts.append(f"Capo {capo}")
        if tuning:
            meta_parts.append(tuning)

        self.meta_lbl = Label(
            text=" · ".join(meta_parts),
            font_size="12sp",
            halign="right",
            valign="middle",
            size_hint_x=None,
            width=148,
            color=palette["muted"],
        )
        self.meta_lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        self.add_widget(self.title_lbl)
        self.add_widget(self.meta_lbl)
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *_):
        r, g, b, a = self.palette["surface"]
        if self._pressed:
            self._bg_color.rgba = (min(1.0, r * 1.2 + 0.04), min(1.0, g * 1.2 + 0.04), min(1.0, b * 1.2 + 0.04), a)
        else:
            self._bg_color.rgba = self.palette["surface"]
        self._bg_rect.pos = self.pos
        self._bg_rect.size = self.size
        self._bd_color.rgba = self.palette["accent"] if self._pressed else self.palette["border"]
        self._bd_line.rounded_rectangle = (self.x, self.y, self.width, self.height, 10)

    def on_press(self):
        self._pressed = True
        self._sync()

    def on_release(self):
        self._pressed = False
        self._sync()


def get_db_path():
    app = App.get_running_app()
    if platform == "android" and app and app.user_data_dir:
        return os.path.join(app.user_data_dir, "songs.db")
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, "preview_songs.db")


def init_db(db_path):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS songs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT UNIQUE NOT NULL,
            key_sig TEXT NOT NULL DEFAULT '',
            capo TEXT NOT NULL DEFAULT '',
            tuning TEXT NOT NULL DEFAULT 'Standard',
            content TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


class SongEditorPopup(Popup):
    def __init__(self, on_save, palette, song=None, initial_font_size=DEFAULT_FONT_SIZE, **kwargs):
        is_edit = song is not None
        super().__init__(
            title="Edit Song" if is_edit else "New Song",
            size_hint=(0.96, 0.92),
            background="",
            background_color=palette["surface"],
            title_color=palette["text"],
            separator_color=palette["border"],
            **kwargs,
        )
        self.on_save = on_save
        self.song_id = song["id"] if song else None

        root = BoxLayout(orientation="vertical", padding=12, spacing=10)
        with root.canvas.before:
            Color(*palette["surface"])
            self._rect = Rectangle(pos=root.pos, size=root.size)
        root.bind(
            pos=lambda inst, *_: setattr(self._rect, "pos", inst.pos),
            size=lambda inst, *_: setattr(self._rect, "size", inst.size),
        )

        self.title_input = TextInput(
            text=song["title"] if song else "",
            hint_text="Song name",
            size_hint_y=None,
            height=48,
            multiline=False,
            font_size=f"{initial_font_size}sp",
            background_normal="",
            background_color=palette["surface_alt"],
            foreground_color=palette["text"],
            hint_text_color=palette["muted"],
            cursor_color=palette["accent"],
            padding=(12, 12),
        )

        meta_grid = GridLayout(cols=3, size_hint_y=None, height=46, spacing=8)
        self.key_input = TextInput(
            text=song["key_sig"] if song else "",
            hint_text="Key (e.g. C, Am)",
            multiline=False,
            font_size="15sp",
            background_normal="",
            background_color=palette["surface_alt"],
            foreground_color=palette["text"],
            hint_text_color=palette["muted"],
            cursor_color=palette["accent"],
            padding=(10, 10),
        )
        self.capo_input = TextInput(
            text=song["capo"] if song else "",
            hint_text="Capo (e.g. 2)",
            multiline=False,
            font_size="15sp",
            background_normal="",
            background_color=palette["surface_alt"],
            foreground_color=palette["text"],
            hint_text_color=palette["muted"],
            cursor_color=palette["accent"],
            padding=(10, 10),
        )
        self.tuning_input = TextInput(
            text=song["tuning"] if song else "Standard",
            hint_text="Tuning (e.g. EADGBE)",
            multiline=False,
            font_size="15sp",
            background_normal="",
            background_color=palette["surface_alt"],
            foreground_color=palette["text"],
            hint_text_color=palette["muted"],
            cursor_color=palette["accent"],
            padding=(10, 10),
        )
        meta_grid.add_widget(self.key_input)
        meta_grid.add_widget(self.capo_input)
        meta_grid.add_widget(self.tuning_input)

        body_kwargs = {
            "text": song["content"] if song else "",
            "hint_text": "Paste or type chords & lyrics...\n   Am          F\nLine one of the song",
            "font_size": f"{initial_font_size}sp",
            "background_normal": "",
            "background_color": palette["sheet"],
            "foreground_color": palette["text"],
            "hint_text_color": palette["muted"],
            "cursor_color": palette["accent"],
            "padding": (14, 14),
        }
        if MONO_FONT_PATH:
            body_kwargs["font_name"] = MONO_FONT_PATH
        self.body_input = TextInput(**body_kwargs)

        btns = BoxLayout(size_hint_y=None, height=48, spacing=10)
        cancel_btn = PillButton(
            text="Cancel",
            fill_color=palette["surface_alt"],
            border_color=palette["border"],
            text_color=palette["text"],
        )
        save_btn = PillButton(
            text="Save",
            fill_color=palette["accent"],
            border_color=palette["accent"],
            text_color=palette["accent_text"],
            bold=True,
        )
        cancel_btn.bind(on_press=self.dismiss)
        save_btn.bind(on_press=self._save)

        btns.add_widget(cancel_btn)
        btns.add_widget(save_btn)

        root.add_widget(self.title_input)
        root.add_widget(meta_grid)
        root.add_widget(self.body_input)
        root.add_widget(btns)
        self.content = root

    def _save(self, *_):
        title = self.title_input.text.strip()
        key_sig = self.key_input.text.strip()
        capo = self.capo_input.text.strip()
        tuning = self.tuning_input.text.strip() or "Standard"
        content = self.body_input.text
        if title and content.strip():
            self.on_save(self.song_id, title, key_sig, capo, tuning, content)
            self.dismiss()


class HomeScreen(Screen):
    """Homepage: rectangular song tabs only (no preview text, no scroll/text sliders)."""

    def __init__(self, app_ref, **kwargs):
        super().__init__(**kwargs)
        self.app_ref = app_ref
        p = app_ref.palette

        root = BoxLayout(orientation="vertical", padding=10, spacing=10)

        app_bar = BoxLayout(size_hint_y=None, height=54, padding=(12, 6), spacing=8)
        with app_bar.canvas.before:
            self._bar_color = Color(*p["surface"])
            self._bar_rect = RoundedRectangle(pos=app_bar.pos, size=app_bar.size, radius=[12])
        app_bar.bind(pos=self._sync_bar, size=self._sync_bar)

        self.title_lbl = Label(
            text="Guitar Notes",
            bold=True,
            font_size="20sp",
            halign="left",
            valign="middle",
            color=p["text"],
        )
        self.title_lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        self.theme_btn = PillButton(text="Theme", font_size="13sp", size_hint_x=None, width=74, radius=10)
        self.add_btn = PillButton(text="+", font_size="24sp", bold=True, size_hint_x=None, width=48, radius=10)

        self.theme_btn.bind(on_press=lambda *_: app_ref.cycle_theme())
        self.add_btn.bind(on_press=lambda *_: app_ref.open_editor(song_id=None))

        app_bar.add_widget(self.title_lbl)
        app_bar.add_widget(self.theme_btn)
        app_bar.add_widget(self.add_btn)
        root.add_widget(app_bar)

        self.list_scroll = ScrollView(do_scroll_x=False, do_scroll_y=True)
        self.tab_list = GridLayout(cols=1, spacing=8, size_hint_y=None, padding=(0, 2, 0, 12))
        self.tab_list.bind(minimum_height=self.tab_list.setter("height"))
        self.list_scroll.add_widget(self.tab_list)
        root.add_widget(self.list_scroll)

        self.empty_lbl = Label(
            text="No songs yet. Tap '+' to add a song.",
            color=p["muted"],
            font_size="16sp",
            size_hint_y=None,
            height=80,
        )

        self.add_widget(root)

    def _sync_bar(self, instance, *_):
        self._bar_rect.pos = instance.pos
        self._bar_rect.size = instance.size

    def apply_theme(self, p):
        self._bar_color.rgba = p["surface"]
        self.title_lbl.color = p["text"]
        self.empty_lbl.color = p["muted"]
        self.theme_btn.set_palette(p["surface_alt"], p["border"], p["text"])
        self.add_btn.set_palette(p["accent"], p["accent"], p["accent_text"])
        self.refresh_tabs()

    def refresh_tabs(self):
        p = self.app_ref.palette
        songs = self.app_ref.fetch_songs()
        self.tab_list.clear_widgets()

        if not songs:
            self.tab_list.add_widget(self.empty_lbl)
            return

        for song in songs:
            box = SongTabBox(
                song_id=song["id"],
                title=song["title"],
                key_sig=song["key_sig"],
                capo=song["capo"],
                tuning=song["tuning"],
                palette=p,
                size_hint_y=None,
                height=58,
            )
            box.bind(on_release=lambda inst: self.app_ref.open_song(inst.song_id))
            self.tab_list.add_widget(box)


class SongScreen(Screen):
    """Chord sheet reader view: highlighted chords, preserved alignment, speed & text size adjusters."""

    def __init__(self, app_ref, **kwargs):
        super().__init__(**kwargs)
        self.app_ref = app_ref
        self.current_song = None
        p = app_ref.palette

        root = BoxLayout(orientation="vertical", padding=10, spacing=8)

        top_bar = BoxLayout(size_hint_y=None, height=54, padding=(10, 6), spacing=6)
        with top_bar.canvas.before:
            self._bar_color = Color(*p["surface"])
            self._bar_rect = RoundedRectangle(pos=top_bar.pos, size=top_bar.size, radius=[12])
        top_bar.bind(pos=self._sync_bar, size=self._sync_bar)

        self.back_btn = PillButton(text="Back", font_size="14sp", size_hint_x=None, width=68, radius=10)
        self.song_title_lbl = Label(
            text="",
            bold=True,
            font_size="18sp",
            halign="left",
            valign="middle",
            color=p["text"],
        )
        self.song_title_lbl.bind(size=lambda inst, val: setattr(inst, "text_size", val))

        self.edit_btn = PillButton(text="Edit", font_size="13sp", size_hint_x=None, width=60, radius=10)
        self.del_btn = PillButton(text="Del", font_size="13sp", size_hint_x=None, width=56, radius=10)

        self.back_btn.bind(on_press=lambda *_: app_ref.go_home())
        self.edit_btn.bind(on_press=self._edit_current)
        self.del_btn.bind(on_press=self._delete_current)

        top_bar.add_widget(self.back_btn)
        top_bar.add_widget(self.song_title_lbl)
        top_bar.add_widget(self.edit_btn)
        top_bar.add_widget(self.del_btn)
        root.add_widget(top_bar)

        self.meta_bar = Label(
            text="",
            font_size="13sp",
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=26,
            padding=(6, 0),
            color=p["muted"],
        )
        self.meta_bar.bind(size=lambda inst, val: setattr(inst, "text_size", val))
        root.add_widget(self.meta_bar)

        self.scroll_view = ScrollView(do_scroll_x=False, do_scroll_y=True)
        with self.scroll_view.canvas.before:
            self._sheet_color = Color(*p["sheet"])
            self._sheet_rect = RoundedRectangle(pos=self.scroll_view.pos, size=self.scroll_view.size, radius=[12])
            self._sheet_bd_color = Color(*p["border"])
            self._sheet_bd = Line(
                rounded_rectangle=(self.scroll_view.x, self.scroll_view.y, self.scroll_view.width, self.scroll_view.height, 12),
                width=1,
            )
        self.scroll_view.bind(pos=self._sync_sheet, size=self._sync_sheet)

        sheet_kwargs = {
            "text": "",
            "markup": True,
            "font_size": f"{app_ref.current_font_size}sp",
            "halign": "left",
            "valign": "top",
            "size_hint_y": None,
            "padding": (16, 16),
            "color": p["text"],
            "line_height": 1.25,
        }
        if MONO_FONT_PATH:
            sheet_kwargs["font_name"] = MONO_FONT_PATH
        self.sheet_label = Label(**sheet_kwargs)
        self.sheet_label.bind(
            width=lambda inst, val: setattr(inst, "text_size", (val - 32, None)),
            texture_size=lambda inst, val: setattr(inst, "height", val[1] + 52),
        )
        self.scroll_view.add_widget(self.sheet_label)
        root.add_widget(self.scroll_view)

        # Speed & text-size adjusters (only on the song page)
        deck = BoxLayout(orientation="vertical", size_hint_y=None, height=104, padding=(10, 8), spacing=6)
        with deck.canvas.before:
            self._deck_color = Color(*p["surface"])
            self._deck_rect = RoundedRectangle(pos=deck.pos, size=deck.size, radius=[12])
        deck.bind(pos=self._sync_deck, size=self._sync_deck)

        speed_row = BoxLayout(size_hint_y=None, height=40, spacing=6)
        self.speed_label = Label(text="Scroll 25", font_size="13sp", size_hint_x=None, width=84, color=p["muted"])
        self.minus_spd = PillButton(text="-5", font_size="13sp", size_hint_x=None, width=44, radius=10)
        self.speed_slider = Slider(min=5, max=140, value=25, step=1)
        self.plus_spd = PillButton(text="+5", font_size="13sp", size_hint_x=None, width=44, radius=10)

        self.minus_spd.bind(on_press=lambda *_: app_ref.nudge_speed(-5))
        self.plus_spd.bind(on_press=lambda *_: app_ref.nudge_speed(5))
        self.speed_slider.bind(value=lambda _s, v: app_ref.set_speed(int(v)))

        speed_row.add_widget(self.speed_label)
        speed_row.add_widget(self.minus_spd)
        speed_row.add_widget(self.speed_slider)
        speed_row.add_widget(self.plus_spd)

        size_row = BoxLayout(size_hint_y=None, height=40, spacing=6)
        self.size_label = Label(
            text=f"Size {app_ref.current_font_size}sp",
            font_size="13sp",
            size_hint_x=None,
            width=84,
            color=p["muted"],
        )
        self.font_minus = PillButton(text="A-", font_size="13sp", size_hint_x=None, width=44, radius=10)
        self.size_slider = Slider(min=12, max=40, value=app_ref.current_font_size, step=1)
        self.font_plus = PillButton(text="A+", font_size="13sp", size_hint_x=None, width=44, radius=10)

        self.font_minus.bind(on_press=lambda *_: app_ref.set_font_size(app_ref.current_font_size - 2))
        self.font_plus.bind(on_press=lambda *_: app_ref.set_font_size(app_ref.current_font_size + 2))
        self.size_slider.bind(value=lambda _s, v: app_ref.set_font_size(int(v)))

        size_row.add_widget(self.size_label)
        size_row.add_widget(self.font_minus)
        size_row.add_widget(self.size_slider)
        size_row.add_widget(self.font_plus)

        deck.add_widget(speed_row)
        deck.add_widget(size_row)
        root.add_widget(deck)

        controls = BoxLayout(size_hint_y=None, height=52, spacing=8)
        self.play_btn = PillButton(text="Play Scroll", font_size="16sp", bold=True, radius=12)
        self.reset_btn = PillButton(text="Top", font_size="15sp", size_hint_x=0.28, radius=12)

        self.play_btn.bind(on_press=lambda *_: app_ref.toggle_scroll())
        self.reset_btn.bind(on_press=lambda *_: app_ref.reset_top())

        controls.add_widget(self.play_btn)
        controls.add_widget(self.reset_btn)
        root.add_widget(controls)

        self.add_widget(root)

    def _sync_bar(self, inst, *_):
        self._bar_rect.pos = inst.pos
        self._bar_rect.size = inst.size

    def _sync_deck(self, inst, *_):
        self._deck_rect.pos = inst.pos
        self._deck_rect.size = inst.size

    def _sync_sheet(self, inst, *_):
        self._sheet_rect.pos = inst.pos
        self._sheet_rect.size = inst.size
        self._sheet_bd.rounded_rectangle = (inst.x, inst.y, inst.width, inst.height, 12)

    def apply_theme(self, p):
        self._bar_color.rgba = p["surface"]
        self._deck_color.rgba = p["surface"]
        self._sheet_color.rgba = p["sheet"]
        self._sheet_bd_color.rgba = p["border"]

        self.song_title_lbl.color = p["text"]
        self.meta_bar.color = p["muted"]
        self.sheet_label.color = p["text"]
        self.speed_label.color = p["muted"]
        self.size_label.color = p["muted"]

        for btn in (self.back_btn, self.edit_btn, self.minus_spd, self.plus_spd, self.font_minus, self.font_plus, self.reset_btn):
            btn.set_palette(p["surface_alt"], p["border"], p["text"])
        self.del_btn.set_palette(p["danger"], p["border"], p["danger_text"])
        if self.current_song:
            self.sheet_label.text = format_chord_sheet(self.current_song["content"], p)
        self.app_ref.refresh_play_button()

    def load_song(self, song):
        self.current_song = song
        self.song_title_lbl.text = song["title"]
        meta = [
            f"Key: {song['key_sig'] or '-'}",
            f"Capo: {song['capo'] or 'None'}",
            f"Tuning: {song['tuning'] or 'Standard'}",
        ]
        self.meta_bar.text = "   |   ".join(meta)
        self.sheet_label.text = format_chord_sheet(song["content"], self.app_ref.palette)
        self.scroll_view.scroll_y = 1.0

    def _edit_current(self, *_):
        if self.current_song:
            self.app_ref.open_editor(song_id=self.current_song["id"])

    def _delete_current(self, *_):
        if self.current_song:
            self.app_ref.delete_song(self.current_song["id"])


class NotepadScrollerApp(App):
    def build(self):
        if STRICT_ANDROID and platform != "android":
            print("Guitar Notes is configured for Android phones only.")
            sys.exit(1)

        if platform != "android":
            Window.size = (412, 860)

        self.db_path = get_db_path()
        init_db(self.db_path)
        self._set_screen_awake(True)

        self.theme_keys = list(THEMES.keys())
        self.theme_idx = 0
        self.palette = THEMES[self.theme_keys[self.theme_idx]]
        Window.clearcolor = self.palette["bg"]

        self.is_scrolling = False
        self.scroll_event = None
        self.current_font_size = DEFAULT_FONT_SIZE

        self.sm = ScreenManager(transition=SlideTransition(duration=0.18))
        self.home_screen = HomeScreen(self, name="home")
        self.song_screen = SongScreen(self, name="song")
        self.sm.add_widget(self.home_screen)
        self.sm.add_widget(self.song_screen)

        self.home_screen.refresh_tabs()
        self.refresh_play_button()
        return self.sm

    def _set_screen_awake(self, enabled):
        if platform != "android" or autoclass is None or run_on_ui_thread is None:
            return

        @run_on_ui_thread
        def _apply():
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            LayoutParams = autoclass("android.view.WindowManager$LayoutParams")
            activity = PythonActivity.mActivity
            window = activity.getWindow()
            if enabled:
                window.addFlags(LayoutParams.FLAG_KEEP_SCREEN_ON)
            else:
                window.clearFlags(LayoutParams.FLAG_KEEP_SCREEN_ON)

        _apply()

    def cycle_theme(self):
        self.theme_idx = (self.theme_idx + 1) % len(self.theme_keys)
        self.palette = THEMES[self.theme_keys[self.theme_idx]]
        Window.clearcolor = self.palette["bg"]
        self.home_screen.apply_theme(self.palette)
        self.song_screen.apply_theme(self.palette)

    def fetch_songs(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT id, title, key_sig, capo, tuning, content FROM songs ORDER BY id ASC")
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows

    def fetch_song(self, song_id):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT id, title, key_sig, capo, tuning, content FROM songs WHERE id = ?", (song_id,))
        row = cur.fetchone()
        conn.close()
        return dict(row) if row else None

    def open_editor(self, song_id=None):
        self.stop_scroll()
        song = self.fetch_song(song_id) if song_id is not None else None
        SongEditorPopup(
            on_save=self.save_song,
            palette=self.palette,
            song=song,
            initial_font_size=self.current_font_size,
        ).open()

    def save_song(self, song_id, title, key_sig, capo, tuning, content):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        if song_id is not None:
            cur.execute(
                """
                UPDATE songs
                SET title = ?, key_sig = ?, capo = ?, tuning = ?, content = ?
                WHERE id = ?
                """,
                (title, key_sig, capo, tuning, content, song_id),
            )
            saved_id = song_id
        else:
            cur.execute(
                """
                INSERT INTO songs (title, key_sig, capo, tuning, content)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(title) DO UPDATE SET
                    key_sig = excluded.key_sig,
                    capo = excluded.capo,
                    tuning = excluded.tuning,
                    content = excluded.content
                """,
                (title, key_sig, capo, tuning, content),
            )
            cur.execute("SELECT id FROM songs WHERE title = ?", (title,))
            row = cur.fetchone()
            saved_id = row[0] if row else None
        conn.commit()
        conn.close()

        self.home_screen.refresh_tabs()
        if self.sm.current == "song" and saved_id is not None:
            updated = self.fetch_song(saved_id)
            if updated:
                self.song_screen.load_song(updated)

    def open_song(self, song_id):
        self.stop_scroll()
        song = self.fetch_song(song_id)
        if not song:
            return
        self.song_screen.load_song(song)
        self.sm.transition.direction = "left"
        self.sm.current = "song"

    def delete_song(self, song_id):
        self.stop_scroll()
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute("DELETE FROM songs WHERE id = ?", (song_id,))
        conn.commit()
        conn.close()
        self.home_screen.refresh_tabs()
        self.go_home()

    def go_home(self):
        self.stop_scroll()
        self.home_screen.refresh_tabs()
        self.sm.transition.direction = "right"
        self.sm.current = "home"

    def nudge_speed(self, delta):
        slider = self.song_screen.speed_slider
        self.set_speed(max(slider.min, min(slider.max, slider.value + delta)))

    def set_speed(self, val):
        val = int(val)
        slider = self.song_screen.speed_slider
        if int(slider.value) != val:
            slider.value = val
        self.song_screen.speed_label.text = f"Scroll {val}"

    def set_font_size(self, size):
        size = max(12, min(40, int(size)))
        self.current_font_size = size
        sc = self.song_screen
        sc.sheet_label.font_size = f"{size}sp"
        sc.size_label.text = f"Size {size}sp"
        if int(sc.size_slider.value) != size:
            sc.size_slider.value = size

    def refresh_play_button(self):
        p = self.palette
        btn = self.song_screen.play_btn
        if self.is_scrolling:
            btn.text = "Pause"
            btn.set_palette(p["accent"], p["accent"], p["accent_text"])
        else:
            btn.text = "Play Scroll"
            btn.set_palette(p["play"], p["play"], p["play_text"])

    def toggle_scroll(self):
        if self.is_scrolling:
            self.stop_scroll()
        else:
            self.is_scrolling = True
            self.scroll_event = Clock.schedule_interval(self._tick_scroll, 1 / 60)
            self.refresh_play_button()

    def stop_scroll(self):
        self.is_scrolling = False
        if self.scroll_event is not None:
            self.scroll_event.cancel()
            self.scroll_event = None
        self.refresh_play_button()

    def _tick_scroll(self, dt):
        sv = self.song_screen.scroll_view
        lbl = self.song_screen.sheet_label
        scrollable = lbl.height - sv.height
        if scrollable <= 0:
            self.stop_scroll()
            return

        speed = self.song_screen.speed_slider.value
        delta_y = (speed * dt) / scrollable
        next_y = sv.scroll_y - delta_y
        if next_y <= 0.0:
            sv.scroll_y = 0.0
            self.stop_scroll()
        else:
            sv.scroll_y = next_y

    def reset_top(self):
        self.stop_scroll()
        self.song_screen.scroll_view.scroll_y = 1.0


if __name__ == "__main__":
    NotepadScrollerApp().run()