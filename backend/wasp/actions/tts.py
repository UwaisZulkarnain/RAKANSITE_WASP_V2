import logging
import queue
import threading
import time

log = logging.getLogger("wasp.tts")


class TTS:
    def __init__(self, warnings_dir, enabled: bool) -> None:
        self.warnings_dir = warnings_dir
        self.enabled = enabled
        self.queue = queue.Queue(maxsize=8)
        self.mixer = None
        if enabled:
            try:
                import pygame
                pygame.mixer.init()
                self.mixer = pygame
                log.info("audio system ready")
            except Exception as exc:
                log.warning("audio unavailable: %s", type(exc).__name__)
        threading.Thread(target=self._worker, daemon=True, name="tts").start()

    def _worker(self) -> None:
        while True:
            text = self.queue.get()
            if not self.enabled or self.mixer is None:
                log.info("[tts] %s", text)
                continue
            path = self.path_for(text)
            if path.exists():
                try:
                    self.mixer.mixer.music.load(str(path))
                    self.mixer.mixer.music.play()
                    while self.mixer.mixer.music.get_busy():
                        time.sleep(0.1)
                except Exception as exc:
                    log.warning("audio playback failed: %s", type(exc).__name__)
            else:
                log.warning("[tts] missing audio file %s", path.name)
                log.info("[tts] %s", text)

    def path_for(self, text: str):
        safe_name = text.replace(" ", "_").replace("!", "").replace(".", "").replace(":", "").replace(",", "")
        return self.warnings_dir / (safe_name + ".mp3")

    def say(self, text: str) -> None:
        try:
            self.queue.put_nowait(text)
        except queue.Full:
            log.warning("tts queue full; warning dropped")
