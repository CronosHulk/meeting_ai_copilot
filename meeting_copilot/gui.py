import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from meeting_copilot.audio import resolve_audio_source, resolve_mic_source
from meeting_copilot.config import AppConfig
from meeting_copilot.live_transcription import LiveTranscriptEvent, run_live_transcription
from meeting_copilot.paths import create_recording_session_dir
from meeting_copilot.recorder import (
    build_archive_recording_command,
    start_process,
    stop_process,
)
from meeting_copilot.screens import Screen, ScreenSelector
from meeting_copilot.summarizer import OllamaSummarizer, summarize_video
from meeting_copilot.transcriber import WhisperTranscriber, effective_model_size
from meeting_copilot.translator import OllamaServer, OllamaTranslator

QUESTION_STARTERS = {
    "what",
    "why",
    "how",
    "when",
    "where",
    "who",
    "which",
    "can",
    "could",
    "would",
    "should",
    "do",
    "does",
    "did",
    "is",
    "are",
    "am",
    "will",
    "explain",
    "describe",
}

LANGUAGE_OPTIONS = {
    "Auto": "auto",
    "English": "en",
    "Ukrainian": "uk",
}

LANGUAGE_LABELS_BY_CODE = {code: label for label, code in LANGUAGE_OPTIONS.items()}


class MeetingCopilotApp:
    def __init__(self, config: AppConfig, screens: list[Screen]) -> None:
        self.config = config
        self.screens = screens
        self.selector = ScreenSelector(screens)

        self.root = tk.Tk()
        self.root.title("Meeting AI Copilot")
        self.root.geometry("960x720")
        self.root.minsize(720, 520)
        self.root.configure(bg="#111318")

        self.ui_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.transcriber: WhisperTranscriber | None = None
        self.translator: OllamaTranslator | None = None
        self.ollama_server: OllamaServer | None = None
        self.recording_processes: list[subprocess.Popen[str]] = []
        self.live_process: subprocess.Popen[bytes] | None = None
        self.live_stop_event: threading.Event | None = None
        self.recording_thread: threading.Thread | None = None
        self.current_session_dir: Path | None = None
        self.current_archive_path: Path | None = None
        self.current_summary_path: Path | None = None
        self.is_recording = False
        self.transcriber_ready = False
        self.gemma_ready = False
        self.utterances: list[dict[str, str | int]] = []

        self.transcriber_status_var = tk.StringVar(value="Transcription model: loading")
        self.gemma_status_var = tk.StringVar(value="Gemma model: loading")
        self.meeting_status_var = tk.StringVar(value="Meeting: idle")
        self.screen_var = tk.StringVar(value=self._default_screen_value())
        self.language_var = tk.StringVar(value=self._default_language_value())
        self.action_var = tk.StringVar(value="Start")

        self._configure_styles()
        self._build_ui()
        self._start_model_workers()
        self._poll_ui_queue()

        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def run(self) -> None:
        self.root.mainloop()

    def _configure_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "TCombobox",
            fieldbackground="#1b1f2a",
            background="#1b1f2a",
            foreground="#f5f7fb",
            arrowcolor="#f5f7fb",
            bordercolor="#343a46",
            lightcolor="#343a46",
            darkcolor="#343a46",
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", "#1b1f2a")],
            selectbackground=[("readonly", "#1b1f2a")],
            selectforeground=[("readonly", "#f5f7fb")],
            foreground=[("readonly", "#f5f7fb")],
        )
        style.configure(
            "Copilot.TButton",
            background="#2f6feb",
            foreground="#ffffff",
            borderwidth=0,
            focusthickness=0,
            padding=(18, 8),
        )
        style.map(
            "Copilot.TButton",
            background=[("disabled", "#343a46"), ("active", "#3f7ff5")],
            foreground=[("disabled", "#89909c")],
        )

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(5, weight=1)

        self._add_status_row(0, self.transcriber_status_var)
        self._add_status_row(1, self.gemma_status_var)
        self._add_status_row(2, self.meeting_status_var)

        controls = tk.Frame(self.root, bg="#111318", padx=18, pady=12)
        controls.grid(row=3, column=0, sticky="ew")
        controls.columnconfigure(1, weight=1)
        controls.columnconfigure(3, weight=0)

        tk.Label(
            controls,
            text="Screen",
            bg="#111318",
            fg="#aeb6c3",
            font=("Arial", 11),
        ).grid(row=0, column=0, sticky="w", padx=(0, 10))

        values = ["primary", *[screen.name for screen in self.screens]]
        self.screen_select = ttk.Combobox(
            controls,
            textvariable=self.screen_var,
            values=values,
            state="readonly",
        )
        self.screen_select.grid(row=0, column=1, sticky="ew", padx=(0, 12))

        tk.Label(
            controls,
            text="Language",
            bg="#111318",
            fg="#aeb6c3",
            font=("Arial", 11),
        ).grid(row=0, column=2, sticky="w", padx=(0, 10))

        self.language_select = ttk.Combobox(
            controls,
            textvariable=self.language_var,
            values=list(LANGUAGE_OPTIONS.keys()),
            state="readonly",
            width=12,
        )
        self.language_select.grid(row=0, column=3, sticky="ew", padx=(0, 12))

        self.action_button = ttk.Button(
            controls,
            textvariable=self.action_var,
            style="Copilot.TButton",
            command=self.toggle_recording,
            state="disabled",
        )
        self.action_button.grid(row=0, column=4, sticky="e")

        separator = tk.Frame(self.root, height=1, bg="#282d36")
        separator.grid(row=4, column=0, sticky="ew")

        chat_frame = tk.Frame(self.root, bg="#111318")
        chat_frame.grid(row=5, column=0, sticky="nsew")
        chat_frame.columnconfigure(0, weight=1)
        chat_frame.rowconfigure(0, weight=1)

        self.chat = tk.Text(
            chat_frame,
            bg="#111318",
            fg="#f5f7fb",
            insertbackground="#f5f7fb",
            borderwidth=0,
            highlightthickness=0,
            padx=24,
            pady=22,
            wrap="word",
            font=("Arial", 16),
            cursor="arrow",
        )
        self.chat.grid(row=0, column=0, sticky="nsew")
        self.chat.configure(state="disabled")
        self.chat.tag_configure("english", foreground="#f5f7fb", spacing1=8)
        self.chat.tag_configure(
            "translation",
            foreground="#6d7480",
            lmargin1=28,
            lmargin2=28,
            font=("Arial", 15),
        )
        self.chat.tag_configure("spacer", font=("Arial", 8))

        scrollbar = ttk.Scrollbar(chat_frame, orient="vertical", command=self.chat.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.chat.configure(yscrollcommand=scrollbar.set)

    def _add_status_row(self, row: int, variable: tk.StringVar) -> None:
        frame = tk.Frame(self.root, bg="#111318", padx=18, pady=10)
        frame.grid(row=row, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)

        label = tk.Label(
            frame,
            textvariable=variable,
            bg="#111318",
            fg="#f5f7fb",
            anchor="w",
            font=("Arial", 12),
        )
        label.grid(row=0, column=0, sticky="ew")

        dot = tk.Label(frame, text="●", bg="#111318", fg="#6d7480", font=("Arial", 14))
        dot.grid(row=0, column=1, sticky="e")

        variable.trace_add("write", lambda *_args, dot=dot, var=variable: self._sync_dot(dot, var))

        separator = tk.Frame(self.root, height=1, bg="#282d36")
        separator.grid(row=row, column=0, sticky="sew")

    def _sync_dot(self, dot: tk.Label, variable: tk.StringVar) -> None:
        value = variable.get().lower()
        if "ready" in value:
            dot.configure(fg="#3fb950")
        elif "error" in value:
            dot.configure(fg="#f85149")
        else:
            dot.configure(fg="#d29922")

    def _default_screen_value(self) -> str:
        if self.config.default_screen:
            return self.config.default_screen
        return "primary"

    def _default_language_value(self) -> str:
        language = self.config.transcriber.language or "auto"
        return LANGUAGE_LABELS_BY_CODE.get(language, "Auto")

    def _selected_language_code(self) -> str:
        return LANGUAGE_OPTIONS.get(self.language_var.get(), "en")

    def _start_model_workers(self) -> None:
        threading.Thread(target=self._load_transcriber, daemon=True).start()
        threading.Thread(target=self._prepare_gemma, daemon=True).start()

    def _load_transcriber(self) -> None:
        try:
            self.transcriber = WhisperTranscriber(
                model_size=self.config.transcriber.model_size,
                device=self.config.transcriber.device,
                compute_type=self.config.transcriber.compute_type,
                language=self.config.transcriber.language,
                vad_filter=self.config.transcriber.vad_filter,
            )
        except Exception as error:
            self.ui_queue.put(("transcriber_error", str(error)))
        else:
            self.ui_queue.put(("transcriber_ready", None))

    def _prepare_gemma(self) -> None:
        if not self.config.translator.enabled:
            self.ui_queue.put(("gemma_ready", None))
            return

        try:
            self.ollama_server = OllamaServer(
                base_url=self.config.translator.base_url,
                model=self.config.translator.model,
                timeout_seconds=self.config.translator.timeout_seconds,
            )
            self.ollama_server.__enter__()
            self.translator = OllamaTranslator(
                model=self.config.translator.model,
                base_url=self.config.translator.base_url,
                source_lang=self.config.translator.source_lang,
                target_lang=self.config.translator.target_lang,
                timeout_seconds=self.config.translator.timeout_seconds,
            )
        except Exception as error:
            self.ui_queue.put(("gemma_error", str(error)))
        else:
            self.ui_queue.put(("gemma_ready", None))

    def _poll_ui_queue(self) -> None:
        while True:
            try:
                event, payload = self.ui_queue.get_nowait()
            except queue.Empty:
                break

            self._handle_ui_event(event, payload)

        self.root.after(100, self._poll_ui_queue)

    def _handle_ui_event(self, event: str, payload: object) -> None:
        if event == "transcriber_ready":
            self.transcriber_ready = True
            self.transcriber_status_var.set("Transcription model: ready")
            self._sync_action_state()
        elif event == "transcriber_error":
            self.transcriber_status_var.set(f"Transcription model: error - {payload}")
        elif event == "gemma_ready":
            self.gemma_ready = True
            self.gemma_status_var.set("Gemma model: ready")
            self._sync_action_state()
        elif event == "gemma_error":
            self.gemma_status_var.set(f"Gemma model: error - {payload}")
        elif event == "transcript":
            self._append_transcript(payload)
        elif event == "recording_stopped":
            self.is_recording = False
            self.action_var.set("Start")
            self._sync_action_state()
        elif event == "recording_error":
            self.is_recording = False
            self.action_var.set("Start")
            self.meeting_status_var.set("Meeting: error")
            self._sync_action_state()
            self._show_error_window("Recording error", str(payload))
        elif event == "summary_started":
            self.meeting_status_var.set("Meeting analysis: running")
        elif event == "summary_ready":
            self.meeting_status_var.set(f"Meeting analysis: complete - saved to {payload}")
        elif event == "summary_error":
            self.meeting_status_var.set(f"Meeting analysis: error - {payload}")
            self._show_error_window("Summary error", str(payload))
        elif event == "meeting_idle":
            self.meeting_status_var.set("Meeting: stopped")
        elif event == "quick_answer_ready":
            text_widget, answer = payload
            self._set_answer_text(text_widget, str(answer))
        elif event == "quick_answer_error":
            self._show_error_window("Quick Answer error", str(payload))

    def _sync_action_state(self) -> None:
        if self.is_recording:
            self.action_button.configure(state="normal")
            self.screen_select.configure(state="disabled")
            self.language_select.configure(state="disabled")
            return

        state = "normal" if self.transcriber_ready and self.gemma_ready else "disabled"
        self.action_button.configure(state=state)
        self.screen_select.configure(state="readonly")
        self.language_select.configure(state="readonly")

    def toggle_recording(self) -> None:
        if self.is_recording:
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self) -> None:
        if self.transcriber is None:
            return

        try:
            selected_screen = self.selector.select(self.screen_var.get())
        except ValueError as error:
            self._show_error_window("Screen error", str(error))
            return

        selected_language = self._selected_language_code()
        target_model_size = effective_model_size(
            self.config.transcriber.model_size,
            selected_language,
        )
        if self.transcriber.model_size != target_model_size:
            self.transcriber_status_var.set(
                f"Transcription model: switching to {target_model_size}"
            )
            self.root.update_idletasks()
            try:
                self.transcriber = WhisperTranscriber(
                    model_size=self.config.transcriber.model_size,
                    device=self.config.transcriber.device,
                    compute_type=self.config.transcriber.compute_type,
                    language=selected_language,
                    vad_filter=self.config.transcriber.vad_filter,
                )
            except Exception as error:
                self.transcriber_status_var.set(f"Transcription model: error - {error}")
                return
            self.transcriber_status_var.set(f"Transcription model: ready ({target_model_size})")

        self.transcriber.language = None if selected_language == "auto" else selected_language
        if self.translator is not None:
            self.translator.source_lang = selected_language

        self.is_recording = True
        self.action_var.set("Stop")
        self.meeting_status_var.set("Meeting: recording")
        self._sync_action_state()

        self.live_stop_event = threading.Event()
        self.recording_thread = threading.Thread(
            target=self._recording_worker,
            args=(selected_screen,),
            daemon=True,
        )
        self.recording_thread.start()

    def _recording_worker(self, selected_screen: Screen) -> None:
        try:
            session_dir = create_recording_session_dir(self.config.output_dir)
            archive_output_path = session_dir / "meeting.mp4"
            summary_output_path = session_dir / "summary.md"
            self.current_session_dir = session_dir
            self.current_archive_path = archive_output_path
            self.current_summary_path = summary_output_path

            system_audio_source = resolve_audio_source(self.config.system_audio_source)
            mic_source = resolve_mic_source(self.config.mic_source)

            archive_command = build_archive_recording_command(
                screen=selected_screen,
                output_path=archive_output_path,
                display=self.config.display,
                system_audio_source=system_audio_source,
                mic_source=mic_source,
                fps=self.config.fps,
                system_volume=self.config.archive_system_volume,
                mic_volume=self.config.archive_mic_volume,
            )

            self.recording_processes = [start_process(archive_command)]

            run_live_transcription(
                system_audio_source=system_audio_source,
                transcriber=self.transcriber,
                chunk_seconds=self.config.live_transcription.chunk_seconds,
                translator=self.translator,
                on_transcript=lambda item: self.ui_queue.put(("transcript", item)),
                stop_event=self.live_stop_event,
                on_process_started=self._set_live_process,
            )
        except Exception as error:
            self.ui_queue.put(("recording_error", str(error)))
        finally:
            self._stop_processes()
            self.ui_queue.put(("recording_stopped", None))

            if (
                self.config.summary.enabled
                and self.current_archive_path
                and self.current_summary_path
            ):
                self.ui_queue.put(("summary_started", None))
                self._summarize_current_recording()
            else:
                self.ui_queue.put(("meeting_idle", None))

    def _set_live_process(self, process: subprocess.Popen[bytes]) -> None:
        self.live_process = process

    def stop_recording(self) -> None:
        if self.live_stop_event is not None:
            self.live_stop_event.set()

        if self.live_process is not None and self.live_process.poll() is None:
            self.live_process.terminate()

        self._stop_processes()

    def _stop_processes(self) -> None:
        for process in self.recording_processes:
            stop_process(process)

        self.recording_processes = []

    def _summarize_current_recording(self) -> None:
        if self.current_archive_path is None or self.current_summary_path is None:
            return

        try:
            summarizer = OllamaSummarizer(
                model=self.config.summary.model,
                base_url=self.config.translator.base_url,
                language=self.config.summary.language,
                timeout_seconds=self.config.summary.timeout_seconds,
            )
            summarize_video(
                video_path=self.current_archive_path,
                summary_path=self.current_summary_path,
                transcriber=self.transcriber,
                summarizer=summarizer,
            )
        except Exception as error:
            self.ui_queue.put(("summary_error", str(error)))
        else:
            self.ui_queue.put(("summary_ready", self.current_summary_path))

    def _append_transcript(self, payload: object) -> None:
        if not isinstance(payload, LiveTranscriptEvent):
            return

        utterance_index = len(self.utterances)
        self.utterances.append(
            {
                "index": utterance_index,
                "text": payload.text,
                "translation": payload.translation or "",
            }
        )

        tag = f"utterance_{utterance_index}"
        self.chat.tag_configure(tag)
        self.chat.tag_bind(
            tag, "<Button-1>", lambda _event, index=utterance_index: self.answer_clicked(index)
        )
        self.chat.tag_bind(tag, "<Enter>", lambda _event: self.chat.configure(cursor="hand2"))
        self.chat.tag_bind(tag, "<Leave>", lambda _event: self.chat.configure(cursor="arrow"))

        self.chat.configure(state="normal")
        self.chat.insert("end", f"{payload.text}\n", ("english", tag))
        if payload.translation:
            self.chat.insert("end", f"  {payload.translation}\n", ("translation", tag))
        elif payload.error:
            self.chat.insert("end", f"  [{payload.error}]\n", ("translation", tag))
        self.chat.insert("end", "\n", ("spacer",))
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def answer_clicked(self, utterance_index: int) -> None:
        if self.translator is None:
            self._show_error_window("Quick Answer error", "Gemma is not available.")
            return

        context_items = self.utterances[max(0, utterance_index - 2) : utterance_index + 1]
        context = [str(item["text"]) for item in context_items]
        question = self._find_last_question(context)

        if question is None:
            self._show_error_window("Quick Answer", "No question found in the last 3 utterances.")
            return

        text_widget = self._open_answer_window(question, "Thinking...")
        threading.Thread(
            target=self._quick_answer_worker,
            args=(question, context, text_widget),
            daemon=True,
        ).start()

    def _quick_answer_worker(
        self,
        question: str,
        context: list[str],
        text_widget: tk.Text,
    ) -> None:
        try:
            answer = self.translator.answer_question_briefly(question=question, context=context)
        except Exception as error:
            self.ui_queue.put(("quick_answer_error", str(error)))
        else:
            self.ui_queue.put(("quick_answer_ready", (text_widget, answer.text)))

    def _find_last_question(self, texts: list[str]) -> str | None:
        for text in reversed(texts):
            cleaned = text.strip()
            if not cleaned:
                continue

            first_word = cleaned.split(maxsplit=1)[0].strip(".,:;!?").lower()
            if "?" in cleaned or first_word in QUESTION_STARTERS:
                return cleaned

        return None

    def _open_answer_window(self, question: str, answer: str) -> tk.Text:
        window = tk.Toplevel(self.root)
        window.title("Quick Answer")
        window.geometry("620x480")
        window.minsize(420, 320)
        window.configure(bg="#111318")
        window.columnconfigure(0, weight=1)
        window.rowconfigure(2, weight=1)

        tk.Label(
            window,
            text="Question",
            bg="#111318",
            fg="#aeb6c3",
            anchor="w",
            padx=18,
            pady=10,
            font=("Arial", 11),
        ).grid(row=0, column=0, sticky="ew")

        tk.Label(
            window,
            text=question,
            bg="#111318",
            fg="#f5f7fb",
            anchor="w",
            justify="left",
            wraplength=560,
            padx=18,
            pady=4,
            font=("Arial", 14),
        ).grid(row=1, column=0, sticky="ew")

        text = tk.Text(
            window,
            bg="#111318",
            fg="#f5f7fb",
            borderwidth=0,
            highlightthickness=0,
            padx=18,
            pady=16,
            wrap="word",
            font=("Arial", 15),
        )
        text.grid(row=2, column=0, sticky="nsew")
        text.insert("1.0", answer)
        text.configure(state="disabled")
        return text

    def _set_answer_text(self, text_widget: tk.Text, answer: str) -> None:
        if not text_widget.winfo_exists():
            return

        text_widget.configure(state="normal")
        text_widget.delete("1.0", "end")
        text_widget.insert("1.0", answer)
        text_widget.configure(state="disabled")

    def _show_error_window(self, title: str, message: str) -> None:
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry("520x220")
        window.configure(bg="#111318")
        window.columnconfigure(0, weight=1)

        tk.Label(
            window,
            text=message,
            bg="#111318",
            fg="#f5f7fb",
            justify="left",
            wraplength=470,
            padx=18,
            pady=18,
            font=("Arial", 12),
        ).grid(row=0, column=0, sticky="nsew")

    def close(self) -> None:
        self.stop_recording()

        if self.ollama_server is not None:
            self.ollama_server.__exit__(None, None, None)
            self.ollama_server = None

        self.root.destroy()
