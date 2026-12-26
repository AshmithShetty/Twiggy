export type AudioRecording = {
  stop: () => Promise<Blob>;
  cancel: () => void;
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

export async function startAudioRecording(): Promise<AudioRecording> {
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
    throw new Error("Audio recording is not supported in this browser. Try a current version of Chrome, Edge, Firefox, or Safari.");
  }

  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const mimeType = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
    "audio/ogg;codecs=opus",
    "audio/wav",
  ].find((candidate) => MediaRecorder.isTypeSupported(candidate));
  let recorder: MediaRecorder;
  try {
    recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
  } catch (error) {
    stream.getTracks().forEach((track) => track.stop());
    throw error;
  }

  const chunks: Blob[] = [];
  let recordingError: Error | null = null;
  recorder.addEventListener("dataavailable", (event: BlobEvent) => {
    if (event.data.size > 0) chunks.push(event.data);
  });
  const releaseMicrophone = (): void => {
    stream.getTracks().forEach((track) => track.stop());
  };
  recorder.addEventListener("error", () => {
    recordingError = new Error("The audio recording failed. Please try again.");
    releaseMicrophone();
  });
  try {
    recorder.start();
  } catch (error) {
    releaseMicrophone();
    throw error;
  }

  let stopped: Promise<Blob> | null = null;
  return {
    stop: () => {
      if (stopped) return stopped;
      stopped = new Promise<Blob>((resolve, reject) => {
        if (recorder.state === "inactive") {
          releaseMicrophone();
          if (recordingError) reject(recordingError);
          else resolve(new Blob(chunks, { type: recorder.mimeType || mimeType || "application/octet-stream" }));
          return;
        }
        recorder.addEventListener(
          "stop",
          () => {
            releaseMicrophone();
            if (recordingError) reject(recordingError);
            else resolve(new Blob(chunks, { type: recorder.mimeType || mimeType || "application/octet-stream" }));
          },
          { once: true },
        );
        recorder.stop();
      });
      return stopped;
    },
    cancel: () => {
      if (recorder.state !== "inactive") recorder.stop();
      releaseMicrophone();
      chunks.length = 0;
    },
  };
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

