type SpeechResultEvent = Event & {
  results: ArrayLike<ArrayLike<{ transcript: string }>>;
};

type SpeechRecognitionLike = {
  lang: string;
  interimResults: boolean;
  onresult: ((event: SpeechResultEvent) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start(): void;
};

type SpeechWindow = Window & {
  SpeechRecognition?: new () => SpeechRecognitionLike;
  webkitSpeechRecognition?: new () => SpeechRecognitionLike;
};

function cleanMarkdown(text: string): string {
  return text
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/[*_`~#]/g, "")
    .replace(/^\s*(?:[-+*]|\d+\.)\s+/gm, "")
    .replace(/₹\s*([\d,]+(?:\.\d+)?)/g, "$1 rupees")
    .replace(/\bmin\b/gi, "minutes")
    .replace(/\s+/g, " ")
    .trim();
}

function speechFriendlyText(markdown: string): string {
  const spokenLines: string[] = [];
  let headers: string[] | null = null;

  for (const line of markdown.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) {
      headers = null;
      continue;
    }

    if (trimmed.includes("|")) {
      const cells = trimmed
        .replace(/^\|/, "")
        .replace(/\|$/, "")
        .split("|")
        .map((cell) => cleanMarkdown(cell));
      if (cells.length > 1) {
        if (cells.every((cell) => /^:?-{3,}:?$/.test(cell))) continue;
        if (!headers) {
          headers = cells;
          continue;
        }
        spokenLines.push(
          cells
            .map((cell, index) => {
              const label = headers?.[index] || `Column ${index + 1}`;
              return `${label.toLowerCase() === "eta" ? "Estimated delivery" : label}: ${cell}`;
            })
            .join(". "),
        );
        continue;
      }
    }

    headers = null;
    spokenLines.push(cleanMarkdown(trimmed));
  }

  return spokenLines.filter(Boolean).join(". ");
}

export function startVoiceInput(onText: (text: string) => void, onState: (active: boolean) => void): void {
  const browser = window as SpeechWindow;
  const Recognition = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
  if (!Recognition) {
    onState(false);
    return;
  }
  const recognition = new Recognition();
  recognition.lang = "en-IN";
  recognition.interimResults = false;
  recognition.onresult = (event) => {
    const transcript = event.results[0]?.[0]?.transcript;
    if (transcript) onText(transcript);
  };
  recognition.onerror = () => onState(false);
  recognition.onend = () => onState(false);
  recognition.start();
  onState(true);
}

export function speak(text: string): void {
  if (!("speechSynthesis" in window)) return;
  const spokenText = speechFriendlyText(text);
  if (!spokenText) return;
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(new SpeechSynthesisUtterance(spokenText));
}

export function stopSpeaking(): void {
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
}

