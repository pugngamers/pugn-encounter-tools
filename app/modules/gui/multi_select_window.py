import time
from dataclasses import dataclass
from pathlib import Path
from tkinter import Canvas, PhotoImage, Toplevel, ttk

from rich.prompt import Prompt

from modules.console import console
from modules.context import context
from responsive_ui import attach_scroll, touch_styles
from modules.gui.scaling import scaled


@dataclass
class Selection:
    button_label: str
    sprite: Path
    button_enable: bool = True


def ask_for_choice(choices: list[Selection], window_title: str = "Choose...") -> str | None:
    if context.gui.is_headless:
        console.print(f"\n[bold]{window_title}[/]")
        for index, choice in enumerate(choices):
            console.print(f"  [bold magenta]\\[{index + 1}][/] " + choice.button_label.replace("\n", " "))
        chosen_index = Prompt.ask(
            "Choose option (number)", show_choices=False, choices=[str(n + 1) for n in range(len(choices))]
        )
        return choices[int(chosen_index) - 1].button_label

    from responsive_ui import Sheet
    sheet=Sheet(context.gui.window,window_title,window_title,'Tap a choice to continue.',preferred=(520,560))
    result=[]
    def choose(label): result.append(label); sheet.box.destroy()
    for selection in choices:
        photo=PhotoImage(master=sheet.box,file=selection.sprite)
        # Keep sprites small enough for a touch list. Never assume a fixed screen resolution.
        factor=max(1,(max(photo.width(),photo.height())+63)//64)
        if factor>1: photo=photo.subsample(factor)
        button=ttk.Button(sheet.body,text=selection.button_label,image=photo,compound='left',
            style='Touch.TButton',state='normal' if selection.button_enable else 'disabled',
            command=lambda label=selection.button_label:choose(label))
        button.image=photo
        button.pack(fill='x',pady=4)
    sheet.button('Cancel',sheet.box.destroy); sheet.wait()
    return result[0] if result else None


def ask_for_confirmation(message: str, window_title: str = "Confirmation") -> bool | None:
    """
    Displays a confirmation window with the given message and Yes/No buttons.

    Parameters:
        message (str): The message to display in the confirmation window.
        window_title (str): The title of the window (default: "Confirmation").

    Returns:
        bool | None: True if 'Yes' is selected, False if 'No' is selected, or None if the window is closed.
    """
    if context.gui.is_headless:
        response = Prompt.ask(message, choices=["Yes", "No"])
        return response == "Yes"

    from responsive_ui import Sheet
    sheet=Sheet(context.gui.window,window_title,window_title,preferred=(480,380))
    sheet.label(message); result=[]
    def choose(value): result.append(value); sheet.box.destroy()
    sheet.button('No / Cancel',lambda:choose(False),True)
    sheet.button('Yes, continue',lambda:choose(True)); sheet.wait()
    return result[0] if result else None


def ask_for_choice_scroll(
    choices: list[Selection],
    window_title: str = "Choose...",
    options_per_row: int = 3,
    button_width: int = 165,
    button_height: int = 165,
    visible_rows: int = 2,
) -> str | None:
    if context.gui.is_headless:
        console.print(f"\n[bold]{window_title}[/]")
        for index, choice in enumerate(choices):
            console.print(f"  [bold magenta]\\[{index + 1}][/] " + choice.button_label.replace("\n", " "))
        chosen_index = Prompt.ask(
            "Choose option (number)", show_choices=False, choices=[str(n + 1) for n in range(len(choices))]
        )
        return choices[int(chosen_index) - 1].button_label

    window = Toplevel(context.gui.window)
    selected_value: str | None = None

    def remove_window(event=None):
        nonlocal window
        window.destroy()
        window = None

    def return_selection(value: str):
        nonlocal selected_value
        selected_value = value
        window.after(50, remove_window)

    scrollbar_width = 20

    window_width = scaled(options_per_row * button_width + scrollbar_width)
    window_height = scaled(visible_rows * button_height + 50)
    window_geometry = (window_width, window_height)

    window.title(window_title)
    window.geometry(f"{window_geometry[0]}x{window_geometry[1]}")
    window.protocol("WM_DELETE_WINDOW", remove_window)
    window.bind("<Escape>", remove_window)

    frame = ttk.Frame(window)
    frame.pack(fill="both", expand=True)

    canvas = Canvas(frame)
    canvas.pack(side="left", fill="both", expand=True)

    touch_styles(canvas)
    scrollbar = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview, style="Touch.Vertical.TScrollbar")
    scrollbar.pack(side="right", fill="y")

    canvas.configure(yscrollcommand=scrollbar.set)
    canvas.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))

    content_frame = ttk.Frame(canvas)
    canvas.create_window((0, 0), window=content_frame, anchor="nw")

    photo_buffer = []
    row = 0
    column = 0

    for selection in choices:
        photo = PhotoImage(master=canvas, file=selection.sprite)
        if photo.width() < scaled(128):
            photo = photo.zoom(scaled(128) // photo.width())

        photo_buffer.append(photo)
        button_frame = ttk.Frame(content_frame, padding=5)
        button_frame.grid(row=row, column=column, sticky="NSWE", padx=5, pady=5)

        button = ttk.Button(
            button_frame,
            text=selection.button_label,
            image=photo,
            compound="top",
            padding=10,
            width=1,
            command=lambda s=selection.button_label: return_selection(s),
        )
        button.grid(sticky="NSWE")
        button.state(["!disabled"] if selection.button_enable else ["disabled"])

        column += 1
        if column >= options_per_row:
            column = 0
            row += 1

    for i in range(options_per_row):
        content_frame.columnconfigure(i, weight=1)

    attach_scroll(canvas, content_frame)

    while window is not None:
        window.update_idletasks()
        window.update()
        time.sleep(1 / 60)

    return selected_value
