"""The Launcher's CPU-Generate ALL Rosters window (leaguewrite05): the save and the settings picked, the new league
previewed, then written into the save after a warning."""
import os
import queue
import re
import threading
from tkinter import messagebox

import leaguesim05 as L
import leaguewrite05 as LW
import rookiegen05 as G

TITLE = "CPU-Generate ALL Rosters"


def _number(var, label, low, high):
    try:
        v = float(var.get().strip().rstrip("%"))
    except ValueError:
        raise ValueError(f"{label}: type a number")
    if not low <= v <= high:
        raise ValueError(f"{label}: {low} to {high}")
    return int(v) if v == int(v) else v


def show(parent, root, tk, ttk, saves, selected=None, done=None):
    """saves: saves05.list_saves' dynasty and owner saves. done(save): after one is written"""
    w = tk.Toplevel(parent)
    w.title(TITLE)
    w.transient(parent)
    f = ttk.Frame(w, padding=12)
    f.pack(fill="both", expand=True)
    f.columnconfigure(0, weight=1)
    f.rowconfigure(6, weight=1)
    ttk.Label(f, wraplength=620, justify="left", text=(
        "Replace every player in a dynasty with a new, CPU-generated league: rookies who have lived through years of "
        "development, retirements, drafts and signings. Only a dynasty with no game played can be picked. Each club "
        "keeps its contracts and budget. Nothing is written until you confirm.")).grid(row=0, column=0, sticky="w")

    line = ttk.Frame(f)
    line.grid(row=1, column=0, sticky="w", pady=(10, 0))
    ttk.Label(line, text="Save").pack(side="left")
    box = ttk.Combobox(line, state="readonly", width=44, values=[x.get("label", x["name"]) for x in saves])
    box.pack(side="left", padx=(10, 0))
    if saves:
        box.current(selected if selected is not None and 0 <= selected < len(saves) else 0)

    book = ttk.Notebook(f)
    book.grid(row=2, column=0, sticky="we", pady=(10, 0))
    watched, inputs = [], []

    def var(value):
        v = tk.StringVar(value=str(value))
        watched.append(v)
        return v

    def tab(title):
        t = ttk.Frame(book, padding=10)
        book.add(t, text=title)
        return t

    def field(t, row, label, value, low, high, help_=""):
        ttk.Label(t, text=label).grid(row=row, column=0, sticky="w", pady=2)
        v = var(value)
        s = ttk.Spinbox(t, textvariable=v, from_=low, to=high, width=7)
        s.grid(row=row, column=1, sticky="w", padx=(10, 10))
        inputs.append(s)
        ttk.Label(t, text=help_, foreground="#666", wraplength=330, justify="left").grid(row=row, column=2,
                                                                                         sticky="w")
        return lambda: _number(v, label, low, high)

    def weights(t, row, label, names, values):
        """a line of small boxes, one per name; -> the reading of them"""
        ttk.Label(t, text=label).grid(row=row, column=0, sticky="nw", pady=2)
        inner = ttk.Frame(t)
        inner.grid(row=row, column=1, columnspan=2, sticky="w", padx=(10, 0), pady=2)
        have = []
        for i, (n, value) in enumerate(zip(names, values)):
            ttk.Label(inner, text=n).grid(row=0, column=i, sticky="w", padx=(0, 8))
            v = var(value)
            e = ttk.Entry(inner, textvariable=v, width=8)
            e.grid(row=1, column=i, sticky="w", padx=(0, 8))
            inputs.append(e)
            have.append((n, v))

        def read():
            out = [_number(v, f"{label}, {n}", 0, 1000) for n, v in have]
            if not sum(out):
                raise ValueError(f"{label}: they can't all be 0")
            return out
        return read

    # ---- the league
    t = tab("League")
    years = field(t, 0, "Years simulated", 20, 1, 40)
    calibration = field(t, 1, "Calibration strength (%)", 100, 0, 100,
                        "100: ratings spread as the save's are now. 0: left as the simulation made them.")
    ttk.Label(t, text="Career Potential mix").grid(row=2, column=0, sticky="nw", pady=2)
    mix = var("game")
    radios = ttk.Frame(t)
    radios.grid(row=2, column=1, columnspan=2, sticky="w", padx=(10, 0))
    for value, label in (("game", "The game's rookie odds (more 1-stars)"), ("2005", "As the save's players now"),
                         ("custom", "My own, below")):
        r = ttk.Radiobutton(radios, text=label, variable=mix, value=value)
        r.pack(anchor="w")
        inputs.append(r)
    custom = weights(t, 3, "My own mix (%)", [f"{n} star" for n in range(1, 6)], (37, 26, 21, 11, 5))
    ttk.Label(t, text="Random seed").grid(row=4, column=0, sticky="w", pady=(8, 2))
    seed = var("")
    e = ttk.Entry(t, textvariable=seed, width=10)
    e.grid(row=4, column=1, sticky="w", padx=(10, 10), pady=(8, 2))
    inputs.append(e)
    ttk.Label(t, text="Empty: a new league each preview. The same number and settings give the same league.",
              foreground="#666", wraplength=330, justify="left").grid(row=4, column=2, sticky="w")

    # ---- the simulation's estimates
    t = tab("Simulation")
    ttk.Label(t, foreground="#666", wraplength=600, justify="left", text=(
        "These are estimates, not read from the game. Your Dynasty Adjustments (development speed, aging, "
        "retirement, rookie quality) apply too.")).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
    estimates = dict(
        contract_expiry=field(t, 1, "Contracts running out (% a winter)", L.SIM["contract_expiry"], 0, 60,
                              "How much players move between clubs."),
        performance=field(t, 2, "Effect of performance (%)", L.SIM["performance"], 0, 200,
                          "How much a good or bad season changes development."),
        performance_luck=field(t, 3, "Luck in performance (%)", L.SIM["performance_luck"], 0, 100,
                               "0: the better player always has the better season."),
        playing_time=field(t, 4, "Effect of playing time (%)", L.SIM["playing_time"], 0, 200,
                           "How much sitting on the bench holds a player back."),
        free_agent_cleanup=field(t, 5, "Unsigned players retiring (%)", L.SIM["free_agent_cleanup"], 0, 50,
                                 "The weakest free agents who also retire each winter."))

    # ---- the rookies
    t = tab("Rookies")
    ages = weights(t, 0, "Draft class ages (weights)", [str(a) for a in range(18, 24)], (1, 1, 1, 0, 0, 0))
    try:
        shares = G.ethnicity_shares(G.read_tables(LW._data(root, "rookie.big")))
    except (LW.LeagueError, G.GeneratorError, OSError, KeyError):
        shares = dict.fromkeys(G.ETHNICITIES, 25)
    eth = weights(t, 1, "Ethnicity (%)", [x.capitalize() for x in G.ETHNICITIES],
                  [f"{shares[x]:.1f}" for x in G.ETHNICITIES])
    ttk.Label(t, foreground="#666", wraplength=600, justify="left", text=(
        "Names come from lists by ethnicity, so a league that's nearly all one of them will repeat names.")).grid(
        row=2, column=0, columnspan=3, sticky="w")
    own_hands = var("0")
    c = ttk.Checkbutton(t, text="Set handedness myself (otherwise as the save's players, by position)",
                        variable=own_hands, onvalue="1", offvalue="0")
    c.grid(row=3, column=0, columnspan=3, sticky="w", pady=(10, 2))
    inputs.append(c)
    bats = weights(t, 4, "Hitters bat (%)", ("Right", "Left", "Switch"), (58, 28, 14))
    lefty = weights(t, 5, "Throw left-handed (%)", ("Pitchers", "1B and OF"), (28, 25))
    ttk.Label(t, foreground="#666", text="C, 2B, 3B and SS always throw right.").grid(row=6, column=0, columnspan=3,
                                                                                      sticky="w")

    def options():
        s = seed.get().strip()
        if s and not s.isdigit():
            raise ValueError("Random seed: a whole number, or empty")
        sim = {n: read() for n, read in estimates.items()}
        sim["calibration"] = calibration()
        sim["star_mix"] = custom() if mix.get() == "custom" else mix.get()
        sim["rookie_age"] = dict(zip((str(a) for a in range(18, 24)), ages()))
        gen = dict(ethnicity=dict(zip(G.ETHNICITIES, eth())))
        if own_hands.get() == "1":
            throws = lefty()
            if max(throws) > 100:
                raise ValueError("Throw left-handed: 0 to 100")
            gen.update(bats_mix=dict(zip("RLS", bats())), pitchers_throw_left=throws[0],
                       fielders_throw_left=throws[1])
        return dict(years=int(years()), seed=int(s) if s else None, sim=sim, generator=gen)

    # ---- preview and write
    status = ttk.Label(f, text="Press Preview to make a league. It takes under a minute.", wraplength=620,
                       justify="left")
    status.grid(row=3, column=0, sticky="w", pady=(10, 0))
    bar = ttk.Progressbar(f, maximum=100)
    bar.grid(row=4, column=0, sticky="we", pady=(4, 6))
    view = ttk.Frame(f)
    view.grid(row=6, column=0, sticky="nsew")
    view.columnconfigure(0, weight=1)
    view.rowconfigure(0, weight=1)
    text = tk.Text(view, height=12, width=80, font=("Consolas", 9), wrap="none", state="disabled")
    text.grid(row=0, column=0, sticky="nsew")
    scroll = ttk.Scrollbar(view, orient="vertical", command=text.yview)
    scroll.grid(row=0, column=1, sticky="ns")
    text.configure(yscrollcommand=scroll.set)
    buttons = ttk.Frame(f)
    buttons.grid(row=7, column=0, sticky="we", pady=(10, 0))
    state = dict(busy=False, made=None, csv=None)
    events = queue.Queue()

    def say(msg, colour="#555"):
        status.configure(text=msg, foreground=colour)

    def show_text(s):
        text.configure(state="normal")
        text.delete("1.0", "end")
        text.insert("1.0", s)
        text.configure(state="disabled")

    def buttons_state():
        busy = state["busy"]
        preview_b.configure(state="disabled" if busy or not saves else "normal",
                            text="Reroll" if state["made"] and not seed.get().strip() else "Preview")
        list_b.configure(state="normal" if state["csv"] and not busy else "disabled")
        write_b.configure(state="normal" if state["made"] and not busy else "disabled")
        close_b.configure(state="disabled" if busy == "write" else "normal")
        box.configure(state="disabled" if busy else "readonly")

    def stale(*_):
        """a setting or the save changed: the preview isn't of these any more"""
        if state["made"]:
            state["made"] = state["csv"] = None
            show_text("")
            say("Settings changed: preview again.")
        buttons_state()

    def run(kind, work):
        state["busy"] = kind
        buttons_state()

        def job():
            try:
                events.put(("done", kind, work()))
            except Exception as ex:
                events.put(("error", kind, ex))
        threading.Thread(target=job, daemon=True).start()
        w.after(100, poll)

    def poll():
        if not w.winfo_exists():
            return
        while not events.empty():
            what, kind, value = events.get()
            if what == "year":
                bar["value"] = 90 * kind / value
                say(f"Simulating year {kind} of {value}...")
                continue
            state["busy"] = False
            bar["value"] = 0
            if what == "error":
                say(f"Nothing was changed: {value}.", "#a33")
            elif kind == "preview":
                folder, made, path, summary = value
                state["made"], state["csv"] = (folder, made), path
                show_text(summary)
                say("This is a preview: the save hasn't changed. Open the player list to see everyone.")
            else:
                state["made"] = None
                say("Done. The dynasty has its new players. The old save is in Saves > Backups.", "#1a7f37")
                messagebox.showinfo(TITLE, "Done. The dynasty has its new players.\n\nThe old save is in Saves > "
                                    "Backups.", parent=w)
                if done:
                    done(value)
            buttons_state()
        if state["busy"]:
            w.after(100, poll)

    def preview():
        try:
            o = options()
        except ValueError as ex:
            return say(str(ex), "#a33")
        save = saves[box.current()]
        state["made"] = state["csv"] = None
        show_text("")
        say("Making the first rookies...")

        def work():
            made = LW.preview(root, save["folder"], o, lambda i, n: events.put(("year", i, n)))
            out = os.path.join(root, "computerized rosters")
            os.makedirs(out, exist_ok=True)
            path = os.path.join(out, re.sub(r"[^\w .-]", "_", save["name"]) + f" seed {made.seed}.csv")
            made.write_csv(path)
            return save["folder"], made, path, made.summary()
        run("preview", work)

    def open_list():
        try:
            os.startfile(state["csv"])
        except (AttributeError, OSError):
            messagebox.showinfo(TITLE, f"The player list is at:\n{state['csv']}", parent=w)

    def write():
        folder, made = state["made"]
        name = saves[box.current()]["name"]
        if not messagebox.askyesno(TITLE, (
                f"This replaces ALL existing players in the dynasty \"{name}\" with the new ones.\n\nThe save is "
                "backed up first (Saves > Backups). Close the game before going on.\n\nReplace every player?"),
                icon="warning", default="no", parent=w):
            return
        say("Writing the new players into the save...")

        def work():
            LW.apply(root, folder, made)
            return folder
        run("write", work)

    preview_b = ttk.Button(buttons, text="Preview", command=preview)
    preview_b.pack(side="left")
    list_b = ttk.Button(buttons, text="Open player list", command=open_list)
    list_b.pack(side="left", padx=6)
    close_b = ttk.Button(buttons, text="Close", command=lambda: close())
    close_b.pack(side="right")
    write_b = ttk.Button(buttons, text="Computerize ALL Rosters", command=write)
    write_b.pack(side="right", padx=(0, 6))

    def close():
        if state["busy"] != "write":  # (not in the middle of writing)
            w.destroy()
    w.protocol("WM_DELETE_WINDOW", close)
    w.bind("<Escape>", lambda _: close())
    for v in watched:
        v.trace_add("write", stale)
    box.bind("<<ComboboxSelected>>", stale)
    buttons_state()
    w.grab_set()
    return w
