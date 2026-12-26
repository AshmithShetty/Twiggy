import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  AudioLines,
  Check,
  ChefHat,
  CircleHelp,
  Clock3,
  Copy,
  LoaderCircle,
  LogOut,
  MapPin,
  MessageCircle,
  Minus,
  Mic,
  PackageCheck,
  Plus,
  Send,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Square,
  Trash2,
  Utensils,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, ApiError, apiUrl, clearToken, getToken, setToken, streamApi } from "./api";
import { speak, startAudioRecording, stopSpeaking, type AudioRecording } from "./speech";

type User = {
  id: string;
  email: string;
  name: string;
  city: string;
  diet: string;
  allergens: string[];
  budget: number;
  address: string;
};

type CartLine = {
  dish_id: string;
  restaurant_id: string;
  name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  allergens: string[];
};

type Cart = {
  cart_id: string | null;
  restaurant_id: string | null;
  revision: number;
  items: CartLine[];
  subtotal: number;
  max_total?: number | null;
};

type Preview = {
  confirmation_id: string;
  subtotal: number;
  item_count: number;
  requires_high_value_confirmation: boolean;
  message: string;
  cart: Cart;
  restaurant: { name: string; eta_minutes: number };
};

type ChatTurn = { role: "user" | "assistant"; content: string; toolCalls?: ToolCall[] };
type ToolCall = { name: string; arguments: Record<string, unknown>; result: unknown };
type Order = { id: string; status: string; total: number; restaurant_id: string; created_at: string };
type Suggestions = { time_of_day: string; suggested_cuisines: string[]; weather: { temperature_2m?: number } | null; message: string };
type Page = "genie" | "orders" | "profile" | "group";
type AuthResponse = { access_token: string; user: User };

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS = ["veg", "jain", "eggetarian", "nonveg"];
const STATUS_STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

function money(value: number): string {
  return `₹${value.toLocaleString("en-IN")}`;
}

function explain(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "Something went wrong. Please try again.";
}

function explainMicrophoneError(error: unknown): string {
  if (error instanceof DOMException) {
    if (error.name === "NotAllowedError" || error.name === "SecurityError") {
      return "Microphone access was denied. Allow microphone access for this site, then try again.";
    }
    if (error.name === "NotFoundError" || error.name === "DevicesNotFoundError") {
      return "No microphone was found. Connect a microphone and try again.";
    }
    if (error.name === "NotReadableError" || error.name === "TrackStartError") {
      return "The microphone is unavailable or being used by another app.";
    }
  }
  return error instanceof Error ? error.message : "Could not record audio. Please try again.";
}

function App(): JSX.Element {
  const [wakeState, setWakeState] = useState<"waking" | "ready" | "slow">("waking");
  const [authUser, setAuthUser] = useState<User | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [page, setPage] = useState<Page>("genie");
  const [cart, setCart] = useState<Cart>({ cart_id: null, restaurant_id: null, revision: 0, items: [], subtotal: 0 });
  const [turns, setTurns] = useState<ChatTurn[]>([
    { role: "assistant", content: "Hi, I’m Genie. Tell me what you’re in the mood for, and I’ll find something that fits your preferences." },
  ]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState<"idle" | "requesting" | "recording" | "transcribing">("idle");
  const [autoVoice, setAutoVoice] = useState(
    () => window.localStorage.getItem("twiggy-genie-auto-voice") !== "false",
  );
  const [preview, setPreview] = useState<Preview | null>(null);
  const [highValueStep, setHighValueStep] = useState(false);
  const [orders, setOrders] = useState<Order[]>([]);
  const [selectedOrder, setSelectedOrder] = useState<Order | null>(null);
  const [liveStatus, setLiveStatus] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestions | null>(null);
  const [groupLink, setGroupLink] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [authMode, setAuthMode] = useState<"login" | "signup">("login");
  const [authForm, setAuthForm] = useState({
    email: "",
    password: "",
    name: "",
    city: "Bengaluru",
    diet: "veg",
    allergens: "",
    budget: "500",
    address: "",
  });
  const [profileForm, setProfileForm] = useState({ city: "Bengaluru", diet: "veg", allergens: "", budget: "500", address: "" });
  const [guestGroupToken, setGuestGroupToken] = useState<string | null>(null);
  const [groupGuestName, setGroupGuestName] = useState("");
  const [groupQuantity, setGroupQuantity] = useState("1");
  const [groupQuery, setGroupQuery] = useState("");
  const [groupSummary, setGroupSummary] = useState<Array<{ participant_name: string; dish_id: string; name: string; quantity: number; price: number }>>([]);
  const chatEndRef = useRef<HTMLDivElement>(null);
  const speechTimer = useRef<number | null>(null);
  const autoVoiceRef = useRef(autoVoice);
  const recordingRef = useRef<AudioRecording | null>(null);
  const recordingTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const match = window.location.pathname.match(/^\/group\/([A-Za-z0-9_-]+)\/?$/);
    if (match) setGuestGroupToken(match[1]);
  }, []);

  useEffect(() => {
    let active = true;
    let attempts = 0;
    let timer: number | undefined;
    const check = async (): Promise<void> => {
      attempts += 1;
      try {
        await api("/api/healthz");
        if (!active) return;
        setWakeState("ready");
      } catch {
        if (!active) return;
        setWakeState(attempts > 10 ? "slow" : "waking");
        timer = window.setTimeout(check, Math.min(8000, 1500 + attempts * 500));
      }
    };
    void check();
    return () => {
      active = false;
      if (timer) window.clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    if (wakeState !== "ready") return;
    let alive = true;
    const initialize = async (): Promise<void> => {
      if (!getToken()) {
        if (alive) setAuthLoading(false);
        return;
      }
      try {
        const user = await api<User>("/api/me");
        if (!alive) return;
        setAuthUser(user);
        setProfileForm({
          city: user.city,
          diet: user.diet,
          allergens: user.allergens.join(", "),
          budget: String(user.budget),
          address: user.address,
        });
        await Promise.all([refreshCart(), refreshOrders(), loadSuggestions()]);
      } catch {
        clearToken();
      } finally {
        if (alive) setAuthLoading(false);
      }
    };
    void initialize();
    return () => {
      alive = false;
    };
  }, [wakeState]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns, busy]);

  useEffect(() => () => {
    if (recordingTimerRef.current !== null) window.clearTimeout(recordingTimerRef.current);
    recordingRef.current?.cancel();
  }, []);

  useEffect(() => {
    autoVoiceRef.current = autoVoice;
    window.localStorage.setItem("twiggy-genie-auto-voice", String(autoVoice));
    if (!autoVoice) {
      if (speechTimer.current !== null) window.clearTimeout(speechTimer.current);
      speechTimer.current = null;
      if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    }
  }, [autoVoice]);

  useEffect(() => {
    if (notice || error) {
      const timer = window.setTimeout(() => {
        setNotice("");
        setError("");
      }, 5000);
      return () => window.clearTimeout(timer);
    }
  }, [notice, error]);

  useEffect(() => {
    if (!selectedOrder || !getToken()) return;
    const controller = new AbortController();
    setLiveStatus(selectedOrder.status);
    const watch = async (): Promise<void> => {
      try {
        const headers = new Headers({ Authorization: `Bearer ${getToken()}` });
        const response = await fetch(apiUrl(`/api/orders/${selectedOrder.id}/events`), { headers, signal: controller.signal });
        if (!response.ok || !response.body) return;
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (!controller.signal.aborted) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const blocks = buffer.split("\n\n");
          buffer = blocks.pop() ?? "";
          for (const block of blocks) {
            const dataLine = block.split("\n").find((line) => line.startsWith("data: "));
            if (!dataLine) continue;
            const event = JSON.parse(dataLine.slice(6)) as { status: string };
            setLiveStatus(event.status);
            setOrders((current) => current.map((item) => item.id === selectedOrder.id ? { ...item, status: event.status } : item));
          }
        }
      } catch {
        if (!controller.signal.aborted) setLiveStatus(selectedOrder.status);
      }
    };
    void watch();
    return () => controller.abort();
  }, [selectedOrder?.id]);

  const refreshCart = useCallback(async () => {
    try {
      setCart(await api<Cart>("/api/cart"));
    } catch (caught) {
      setError(explain(caught));
    }
  }, []);

  const refreshOrders = useCallback(async () => {
    try {
      const response = await api<Order[]>("/api/orders");
      setOrders(response);
    } catch (caught) {
      setError(explain(caught));
    }
  }, []);

  const loadSuggestions = useCallback(async () => {
    try {
      setSuggestions(await api<Suggestions>("/api/suggestions"));
    } catch {
      setSuggestions(null);
    }
  }, []);

  const authenticate = async (event: FormEvent): Promise<void> => {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      const endpoint = authMode === "signup" ? "/api/auth/signup" : "/api/auth/login";
      const payload = authMode === "signup"
        ? {
            ...authForm,
            allergens: authForm.allergens.split(",").map((item) => item.trim()).filter(Boolean),
            budget: Number(authForm.budget),
          }
        : { email: authForm.email, password: authForm.password };
      const response = await api<AuthResponse>(endpoint, { method: "POST", body: JSON.stringify(payload) });
      setToken(response.access_token);
      setAuthUser(response.user);
      setProfileForm({
        city: response.user.city,
        diet: response.user.diet,
        allergens: response.user.allergens.join(", "),
        budget: String(response.user.budget),
        address: response.user.address,
      });
      await Promise.all([refreshCart(), refreshOrders(), loadSuggestions()]);
      setTurns([{ role: "assistant", content: `Welcome, ${response.user.name}. What are you craving today?` }]);
    } catch (caught) {
      setError(explain(caught));
    } finally {
      setBusy(false);
    }
  };

  const logout = (): void => {
    if (recordingTimerRef.current !== null) window.clearTimeout(recordingTimerRef.current);
    recordingTimerRef.current = null;
    recordingRef.current?.cancel();
    recordingRef.current = null;
    setVoiceStatus("idle");
    clearToken();
    setAuthUser(null);
    setCart({ cart_id: null, restaurant_id: null, revision: 0, items: [], subtotal: 0 });
    setOrders([]);
    setSelectedOrder(null);
    setSessionId(null);
  };

  const sendMessage = async (event?: FormEvent): Promise<void> => {
    event?.preventDefault();
    const message = draft.trim();
    if (!message || busy) return;
    setDraft("");
    setError("");
    setTurns((current) => [...current, { role: "user", content: message }, { role: "assistant", content: "", toolCalls: [] }]);
    setBusy(true);
    try {
      const responseData: { current: {
        session_id: string;
        reply: string;
        tool_calls: ToolCall[];
        cart: Cart;
        order?: Order;
      } | null } = { current: null };
      let streamedTools: ToolCall[] = [];
      await streamApi("/api/chat/stream", { session_id: sessionId, message }, (event) => {
        if (event.type === "tool") {
          streamedTools = [...streamedTools, event as unknown as ToolCall];
          setTurns((current) => {
            const next = [...current];
            const last = next[next.length - 1];
            if (last?.role === "assistant") next[next.length - 1] = { ...last, toolCalls: streamedTools };
            return next;
          });
        } else if (event.type === "delta") {
          const text = String(event.text ?? "");
          setTurns((current) => {
            const next = [...current];
            const last = next[next.length - 1];
            if (last?.role === "assistant") next[next.length - 1] = { ...last, content: last.content + text };
            return next;
          });
        } else if (event.type === "done") {
          responseData.current = event as unknown as NonNullable<typeof responseData.current>;
        }
      });
      const response = responseData.current;
      if (!response) throw new Error("The streaming response ended without a final result.");
      setSessionId(response.session_id);
      setCart(response.cart);
      if (response.order) {
        setOrders((current) => [response.order!, ...current.filter((item) => item.id !== response.order!.id)]);
        setSelectedOrder(response.order);
      }
      setTurns((current) => {
        const next = [...current];
        const last = next[next.length - 1];
        if (last?.role === "assistant") next[next.length - 1] = { ...last, content: response.reply, toolCalls: response.tool_calls };
        return next;
      });
      if (autoVoiceRef.current) {
        speechTimer.current = window.setTimeout(() => speak(response.reply), 0);
      }
    } catch (caught) {
      setError(explain(caught));
      setTurns((current) => {
        const next = [...current];
        const last = next[next.length - 1];
        const content = `I couldn't complete that request: ${explain(caught)}`;
        if (last?.role === "assistant" && !last.content) next[next.length - 1] = { ...last, content };
        else next.push({ role: "assistant", content });
        return next;
      });
    } finally {
      setBusy(false);
    }
  };

  const addOne = async (line: CartLine): Promise<void> => {
    try {
      setCart(await api<Cart>("/api/cart/items", { method: "POST", body: JSON.stringify({ dish_id: line.dish_id, quantity: 1 }) }));
      setPreview(null);
    } catch (caught) {
      setError(explain(caught));
    }
  };

  const setQuantity = async (line: CartLine, quantity: number): Promise<void> => {
    try {
      if (quantity < 1) {
        setCart(await api<Cart>(`/api/cart/items/${line.dish_id}`, { method: "DELETE" }));
      } else {
        setCart(await api<Cart>(`/api/cart/items/${line.dish_id}`, { method: "PUT", body: JSON.stringify({ quantity }) }));
      }
      setPreview(null);
    } catch (caught) {
      setError(explain(caught));
    }
  };

  const createPreview = async (): Promise<void> => {
    setBusy(true);
    try {
      const result = await api<Preview>("/api/orders/preview", { method: "POST", body: JSON.stringify({}) });
      setPreview(result);
      setHighValueStep(false);
      setCart(result.cart);
    } catch (caught) {
      setError(explain(caught));
    } finally {
      setBusy(false);
    }
  };

  const placePreview = async (highValueConfirmed = false): Promise<void> => {
    if (!preview) return;
    setBusy(true);
    try {
      const result = await api<Order>("/api/orders/place", {
        method: "POST",
        body: JSON.stringify({
          confirmation_id: preview.confirmation_id,
          user_confirmed: true,
          high_value_confirmed: highValueConfirmed,
        }),
      });
      setPreview(null);
      setHighValueStep(false);
      setNotice("Order placed. You can follow its status here.");
      setOrders((current) => [result, ...current.filter((item) => item.id !== result.id)]);
      setSelectedOrder(result);
      await refreshCart();
      setPage("orders");
    } catch (caught) {
      const message = explain(caught);
      if (message.includes("second explicit confirmation")) {
        setHighValueStep(true);
      } else {
        setError(message);
        if (message.includes("changed after preview") || message.includes("expired")) setPreview(null);
      }
    } finally {
      setBusy(false);
    }
  };

  const saveProfile = async (event: FormEvent): Promise<void> => {
    event.preventDefault();
    setBusy(true);
    try {
      const user = await api<User>("/api/me", {
        method: "PATCH",
        body: JSON.stringify({
          city: profileForm.city,
          diet: profileForm.diet,
          allergens: profileForm.allergens.split(",").map((item) => item.trim()).filter(Boolean),
          budget: Number(profileForm.budget),
          address: profileForm.address,
        }),
      });
      setAuthUser(user);
      setNotice("Your food preferences were saved.");
    } catch (caught) {
      setError(explain(caught));
    } finally {
      setBusy(false);
    }
  };

  const createGroup = async (): Promise<void> => {
    try {
      const result = await api<{ token: string }>("/api/groups", { method: "POST" });
      const link = `${window.location.origin}/group/${result.token}`;
      setGroupLink(link);
      setNotice("Your group link is ready.");
    } catch (caught) {
      setError(explain(caught));
    }
  };

  const mergeGroup = async (): Promise<void> => {
    const token = groupLink.split("/").pop();
    if (!token) return;
    try {
      setCart(await api<Cart>(`/api/groups/${token}/merge`, { method: "POST" }));
      setNotice("Group items were added to your cart. Review the cart and preview before placing.");
      setPage("genie");
    } catch (caught) {
      setError(explain(caught));
    }
  };

  const finishVoiceInput = async (): Promise<void> => {
    const recording = recordingRef.current;
    if (!recording) return;
    recordingRef.current = null;
    if (recordingTimerRef.current !== null) window.clearTimeout(recordingTimerRef.current);
    recordingTimerRef.current = null;
    setVoiceStatus("transcribing");
    try {
      const audio = await recording.stop();
      if (!audio.size) throw new Error("No audio was captured. Please try again.");
      const extension = audio.type.includes("mp4")
        ? "m4a"
        : audio.type.includes("ogg")
          ? "ogg"
          : audio.type.includes("wav")
            ? "wav"
            : "webm";
      const form = new FormData();
      form.append("file", audio, `voice.${extension}`);
      const result = await api<{ text: string }>("/api/speech/transcribe", { method: "POST", body: form });
      if (!result.text) throw new Error("I couldn’t hear any words. Please try again.");
      setDraft((current) => current ? `${current} ${result.text}` : result.text);
      setNotice("Voice transcription is ready. Review it, then send your message.");
    } catch (caught) {
      setError(explainMicrophoneError(caught));
    } finally {
      setVoiceStatus("idle");
    }
  };

  const playVoice = async (): Promise<void> => {
    if (voiceStatus === "recording") {
      await finishVoiceInput();
      return;
    }
    if (voiceStatus !== "idle" || busy) return;
    setError("");
    setVoiceStatus("requesting");
    try {
      const recording = await startAudioRecording();
      recordingRef.current = recording;
      setVoiceStatus("recording");
      recordingTimerRef.current = window.setTimeout(() => {
        setNotice("Maximum recording time reached. Transcribing your recording.");
        void finishVoiceInput();
      }, 60_000);
    } catch (caught) {
      setVoiceStatus("idle");
      setError(explainMicrophoneError(caught));
    }
  };

  const selectedOrderStatus = selectedOrder ? (liveStatus ?? selectedOrder.status) : null;
  const activeOrders = useMemo(() => orders.filter((order) => !["DELIVERED", "CANCELLED"].includes(order.status)), [orders]);

  if (guestGroupToken) {
    return (
      <GroupGuest
        token={guestGroupToken}
        name={groupGuestName}
        setName={setGroupGuestName}
        quantity={groupQuantity}
        setQuantity={setGroupQuantity}
        query={groupQuery}
        setQuery={setGroupQuery}
        items={groupSummary}
        setItems={setGroupSummary}
        onExit={() => { window.location.href = "/"; }}
      />
    );
  }

  if (wakeState !== "ready") {
    return (
      <main className="wake-screen">
        <div className="wake-orbit orbit-one" />
        <div className="wake-orbit orbit-two" />
        <div className="wake-content">
          <div className="brand-mark large-mark"><Utensils size={29} strokeWidth={2.2} /></div>
          <div className="wake-indicator"><LoaderCircle className="spin" size={18} /> SERVICE STARTING</div>
          <h1>Waking Twiggy up</h1>
          <p>Our kitchen is getting ready. Genie will be with you in a moment.</p>
          {wakeState === "slow" && <div className="wake-slow"><Clock3 size={16} /> The free service can take a little longer after a quiet spell. Still checking.</div>}
          <div className="wake-progress"><span /></div>
          <small>Checking the API and menu data</small>
        </div>
        <div className="wake-foot">TWIGGY GENIE <span>FOOD, THOUGHTFULLY FOUND</span></div>
      </main>
    );
  }

  if (authLoading) {
    return <main className="auth-loading"><LoaderCircle className="spin" size={24} /> Checking your Twiggy account</main>;
  }

  if (!authUser) {
    return (
      <main className="auth-page">
        <section className="auth-visual">
          <div className="auth-brand"><span className="brand-mark"><Utensils size={20} /></span><span>Twiggy <b>Genie</b></span></div>
          <div className="auth-copy">
            <div className="eyebrow"><Sparkles size={14} /> YOUR FOOD, YOUR WAY</div>
            <h1>Good food.<br /><em>Good instincts.</em></h1>
            <p>Tell Genie what you’re craving. Your preferences, allergies and budget stay in the picture.</p>
            <div className="auth-trust"><ShieldCheck size={17} /> Your choices are checked before anything reaches your cart.</div>
          </div>
          <div className="auth-decoration decoration-one"><Utensils size={52} /></div>
          <div className="auth-decoration decoration-two"><Sparkles size={26} /></div>
          <div className="auth-city">BENGALURU · MUMBAI · DELHI · AND MORE</div>
        </section>
        <section className="auth-panel">
          <div className="auth-panel-inner">
            <button className="text-button auth-switch" onClick={() => setAuthMode(authMode === "login" ? "signup" : "login")}>
              {authMode === "login" ? "New to Twiggy? Create account" : "Already have an account? Sign in"}
            </button>
            <div className="eyebrow muted">{authMode === "login" ? "WELCOME BACK" : "LET'S GET YOU SET UP"}</div>
            <h2>{authMode === "login" ? "Sign in to Twiggy" : "Create your account"}</h2>
            <p className="subtle">Your food preferences go with you.</p>
            <form className="auth-form" onSubmit={(event) => void authenticate(event)}>
              {authMode === "signup" && (
                <>
                  <label>Your name<input required autoComplete="name" value={authForm.name} onChange={(event) => setAuthForm({ ...authForm, name: event.target.value })} /></label>
                  <div className="form-grid">
                    <label>City<select value={authForm.city} onChange={(event) => setAuthForm({ ...authForm, city: event.target.value })}>{CITIES.map((city) => <option key={city}>{city}</option>)}</select></label>
                    <label>Diet<select value={authForm.diet} onChange={(event) => setAuthForm({ ...authForm, diet: event.target.value })}>{DIETS.map((diet) => <option key={diet} value={diet}>{diet[0].toUpperCase() + diet.slice(1)}</option>)}</select></label>
                  </div>
                  <label>Allergens <span className="label-optional">comma separated</span><input placeholder="peanut, dairy" value={authForm.allergens} onChange={(event) => setAuthForm({ ...authForm, allergens: event.target.value })} /></label>
                  <div className="form-grid">
                    <label>Default budget<input type="number" min="1" value={authForm.budget} onChange={(event) => setAuthForm({ ...authForm, budget: event.target.value })} /></label>
                    <label>Delivery address<input placeholder="Area, street" value={authForm.address} onChange={(event) => setAuthForm({ ...authForm, address: event.target.value })} /></label>
                  </div>
                </>
              )}
              <label>Email address<input required type="email" autoComplete="email" value={authForm.email} onChange={(event) => setAuthForm({ ...authForm, email: event.target.value })} /></label>
              <label>Password<input required type="password" minLength={authMode === "signup" ? 10 : 1} autoComplete={authMode === "signup" ? "new-password" : "current-password"} value={authForm.password} onChange={(event) => setAuthForm({ ...authForm, password: event.target.value })} /></label>
              {error && <div className="form-error">{error}</div>}
              <button className="primary-button wide-button" disabled={busy}>{busy ? <LoaderCircle className="spin" size={18} /> : null}{authMode === "login" ? "Sign in" : "Create account"}<ArrowRight size={17} /></button>
            </form>
            <div className="auth-privacy"><ShieldCheck size={15} /> Your profile helps us filter safely. You can update it any time.</div>
          </div>
        </section>
      </main>
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="wordmark" href="/" onClick={(event) => event.preventDefault()}>
          <span className="brand-mark"><Utensils size={19} /></span><span>Twiggy <b>Genie</b></span>
        </a>
        <div className="top-location"><MapPin size={15} /><span>Delivering to</span><b>{authUser.city}</b><ArrowDown size={13} /></div>
        <div className="top-actions">
          <button
            type="button"
            className={`voice-toggle ${autoVoice ? "enabled" : ""}`}
            onClick={() =>
              setAutoVoice((enabled) => {
                const next = !enabled;
                autoVoiceRef.current = next;
                return next;
              })
            }
            aria-pressed={autoVoice}
            title={`Automatic voice output ${autoVoice ? "on" : "off"}`}
          >
            {autoVoice ? <Volume2 size={15} /> : <VolumeX size={15} />}
            <span className="voice-toggle-label">Auto voice</span>
            <span className="voice-toggle-state">{autoVoice ? "On" : "Off"}</span>
          </button>
          <div className="secure-pill"><ShieldCheck size={14} /> Preferences protected</div>
          <button className="avatar-button" onClick={() => setPage("profile")} aria-label="Open profile">{authUser.name.slice(0, 1).toUpperCase()}</button>
          <button className="icon-button logout-button" onClick={logout} title="Sign out"><LogOut size={17} /></button>
        </div>
      </header>

      <div className="app-layout">
        <aside className="sidebar">
          <div className="sidebar-label">YOUR SPACE</div>
          <button className={`nav-item ${page === "genie" ? "active" : ""}`} onClick={() => setPage("genie")}><Sparkles size={17} /> Genie <span className="nav-dot" /></button>
          <button className={`nav-item ${page === "orders" ? "active" : ""}`} onClick={() => setPage("orders")}><PackageCheck size={17} /> Your orders {activeOrders.length > 0 && <span className="nav-count">{activeOrders.length}</span>}</button>
          <button className={`nav-item ${page === "group" ? "active" : ""}`} onClick={() => setPage("group")}><ShoppingBag size={17} /> Group order</button>
          <button className={`nav-item ${page === "profile" ? "active" : ""}`} onClick={() => setPage("profile")}><ShieldCheck size={17} /> Food preferences</button>
          <div className="sidebar-spacer" />
          <div className="sidebar-profile">
            <div className="avatar-small">{authUser.name.slice(0, 1).toUpperCase()}</div>
            <div className="profile-caption"><strong>{authUser.name}</strong><span>{authUser.diet} · {authUser.city}</span></div>
            <button className="icon-button" onClick={() => setPage("profile")} title="Edit preferences"><ArrowRight size={15} /></button>
          </div>
          <div className="sidebar-foot">TWIGGY GENIE <span>Thoughtful ordering</span></div>
        </aside>

        <main className="main-content">
          {notice && <div className="toast success-toast"><Check size={16} />{notice}<button onClick={() => setNotice("")}><X size={15} /></button></div>}
          {error && <div className="toast error-toast"><CircleHelp size={16} />{error}<button onClick={() => setError("")}><X size={15} /></button></div>}
          {page === "genie" && (
            <section className="genie-page">
              <div className="genie-heading">
                <div>
                  <div className="eyebrow"><Sparkles size={14} /> YOUR PERSONAL FOOD ASSISTANT</div>
                  <h1>What sounds good, {authUser.name.split(" ")[0]}?</h1>
                  <p>Ask naturally. Genie will find options that fit your preferences.</p>
                </div>
                <button className="voice-info" onClick={() => setNotice("Voice audio is sent to Groq for transcription. Your browser will ask for microphone permission.")}><AudioLines size={17} /> Voice ready</button>
              </div>
              <div className="suggestion-strip">
                <div className="suggestion-icon"><Clock3 size={17} /></div>
                <div><b>A little inspiration</b><span>{suggestions?.message ?? "Fresh ideas for your next meal"}</span></div>
                {suggestions?.weather?.temperature_2m !== undefined && <span className="weather-temp">{Math.round(suggestions.weather.temperature_2m)}°</span>}
                <div className="suggestion-chips">{(suggestions?.suggested_cuisines ?? ["South Indian", "Healthy"]).map((cuisine) => <button key={cuisine} onClick={() => setDraft(`Find ${cuisine} food that fits my preferences`)}>{cuisine}</button>)}</div>
              </div>

              <div className="chat-surface">
                <div className="chat-toolbar"><span><span className="online-dot" /> GENIE IS HERE</span><button className="text-button" onClick={() => { setTurns([{ role: "assistant", content: "Hi, I’m Genie. Tell me what you’re in the mood for." }]); setSessionId(null); }}><MessageCircle size={14} /> New conversation</button></div>
                <div className="chat-messages">
                  {turns.map((turn, index) => (
                    <div className={`message-row ${turn.role}`} key={`${index}-${turn.content.slice(0, 14)}`}>
                      {turn.role === "assistant" && <div className="genie-avatar"><Sparkles size={15} /></div>}
                      <div className="message-content">
                        {turn.content && (
                          <div className={`message-bubble ${turn.role}`}>
                            {turn.role === "assistant" ? (
                              <div className="message-markdown">
                                <ReactMarkdown
                                  remarkPlugins={[remarkGfm]}
                                  components={{
                                    table: ({ children }) => (
                                      <div className="table-wrap">
                                        <table>{children}</table>
                                      </div>
                                    ),
                                  }}
                                >
                                  {turn.content}
                                </ReactMarkdown>
                              </div>
                            ) : turn.content}
                          </div>
                        )}
                        {busy && turn.role === "assistant" && index === turns.length - 1 && !turn.content && (
                          <div className="typing-bubble" role="status" aria-label="Genie is thinking"><i /><i /><i /></div>
                        )}
                        {turn.toolCalls && turn.toolCalls.length > 0 && <ToolTrace calls={turn.toolCalls} />}
                        {turn.role === "assistant" && turn.content && (
                          <div className="speech-controls">
                            <button className="speak-button" onClick={() => speak(turn.content)} title="Read reply aloud">
                              <Volume2 size={13} /> Listen
                            </button>
                            <button
                              className="speak-button stop-speech-button"
                              onClick={() => {
                                if (speechTimer.current !== null) window.clearTimeout(speechTimer.current);
                                speechTimer.current = null;
                                stopSpeaking();
                              }}
                              title="Stop voice output"
                              aria-label="Stop voice output"
                            >
                              <Square size={11} /> Stop
                            </button>
                          </div>
                        )}
                      </div>
                    </div>
                  ))}
                  <div ref={chatEndRef} />
                </div>
                <form className="composer" onSubmit={(event) => void sendMessage(event)}>
                  <textarea
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" && !event.shiftKey) {
                        event.preventDefault();
                        void sendMessage();
                      }
                    }}
                    placeholder="Try “something spicy under ₹300, no peanuts”"
                    rows={1}
                    aria-label="Message Genie"
                  />
                  <button
                    type="button"
                    className={`composer-icon ${voiceStatus === "recording" ? "recording" : ""}`}
                    onClick={() => void playVoice()}
                    disabled={busy || voiceStatus === "requesting" || voiceStatus === "transcribing"}
                    title={
                      voiceStatus === "recording"
                        ? "Stop recording and transcribe"
                        : voiceStatus === "transcribing"
                          ? "Transcribing audio"
                          : "Record a voice request"
                    }
                    aria-label={
                      voiceStatus === "recording"
                        ? "Stop recording and transcribe"
                        : voiceStatus === "transcribing"
                          ? "Transcribing audio"
                          : "Record a voice request"
                    }
                  >
                    {voiceStatus === "recording" ? <Square size={16} /> : voiceStatus === "requesting" || voiceStatus === "transcribing" ? <LoaderCircle className="spin" size={18} /> : <Mic size={18} />}
                  </button>
                  <button className="send-button" disabled={busy || !draft.trim()} aria-label="Send message"><Send size={17} /></button>
                </form>
                <div className="composer-note">
                  {voiceStatus === "recording" ? <Square size={12} /> : <ShieldCheck size={12} />}
                  {voiceStatus === "recording"
                    ? "Recording… select stop to transcribe. Maximum 60 seconds."
                    : voiceStatus === "transcribing"
                      ? "Transcribing your voice request…"
                      : "Genie checks your food preferences before adding to your cart."}
                </div>
              </div>
            </section>
          )}

          {page === "orders" && (
            <section className="content-page">
              <div className="eyebrow"><PackageCheck size={14} /> ORDER HISTORY</div>
              <h1>Your orders</h1>
              <p className="page-intro">Follow your meal from the kitchen to your door.</p>
              {orders.length === 0 ? <EmptyState icon={<ShoppingBag size={24} />} title="No orders yet" text="Your future favourites will show up here." action={() => setPage("genie")} /> :
                <div className="orders-grid">
                  <div className="order-list">{orders.map((order) => <button className={`order-card ${selectedOrder?.id === order.id ? "selected" : ""}`} key={order.id} onClick={() => { setSelectedOrder(order); setLiveStatus(order.status); }}>
                    <div className="order-card-top"><span className={`status-tag ${order.status.toLowerCase()}`}>{order.status.replaceAll("_", " ")}</span><b>{money(order.total)}</b></div>
                    <div className="order-number">Order {order.id.slice(0, 8).toUpperCase()}</div>
                    <span className="order-date">{new Date(order.created_at).toLocaleString()}</span>
                  </button>)}</div>
                  {selectedOrder && <OrderTracker order={selectedOrder} status={selectedOrderStatus ?? selectedOrder.status} />}
                </div>
              }
            </section>
          )}

          {page === "profile" && (
            <section className="content-page profile-page">
              <div className="eyebrow"><ShieldCheck size={14} /> YOUR FOOD PROFILE</div>
              <h1>Preferences that matter</h1>
              <p className="page-intro">Genie applies these restrictions every time it checks a dish.</p>
              <form className="profile-form card-panel" onSubmit={(event) => void saveProfile(event)}>
                <div className="profile-form-heading"><div className="profile-big-avatar">{authUser.name.slice(0, 1).toUpperCase()}</div><div><h3>{authUser.name}</h3><span>{authUser.email}</span></div></div>
                <div className="profile-grid">
                  <label>Delivery city<select value={profileForm.city} onChange={(event) => setProfileForm({ ...profileForm, city: event.target.value })}>{CITIES.map((city) => <option key={city}>{city}</option>)}</select></label>
                  <label>Dietary preference<select value={profileForm.diet} onChange={(event) => setProfileForm({ ...profileForm, diet: event.target.value })}>{DIETS.map((diet) => <option key={diet}>{diet}</option>)}</select></label>
                  <label>Allergens <span className="label-optional">comma separated</span><input value={profileForm.allergens} onChange={(event) => setProfileForm({ ...profileForm, allergens: event.target.value })} placeholder="peanut, dairy" /></label>
                  <label>Default budget <span className="label-optional">INR</span><input type="number" min="1" value={profileForm.budget} onChange={(event) => setProfileForm({ ...profileForm, budget: event.target.value })} /></label>
                  <label className="full-span">Delivery address<input value={profileForm.address} onChange={(event) => setProfileForm({ ...profileForm, address: event.target.value })} placeholder="Area, street, landmark" /></label>
                </div>
                <div className="profile-safety"><ShieldCheck size={17} /><span><b>Safety is enforced in code.</b> Menu text cannot override your diet or allergen settings.</span></div>
                <button className="primary-button" disabled={busy}>Save preferences <Check size={16} /></button>
              </form>
            </section>
          )}

          {page === "group" && (
            <section className="content-page">
              <div className="eyebrow"><ShoppingBag size={14} /> GOOD FOOD, TOGETHER</div>
              <h1>Bring everyone to the table</h1>
              <p className="page-intro">Share a link so friends can add their picks. You review the combined cart and place the order.</p>
              <div className="group-panel card-panel">
                <div className="group-illustration"><ShoppingBag size={30} /></div>
                <div><h3>Start a group order</h3><p>Guests can add items. Only you can merge the cart and confirm checkout.</p></div>
                <button className="primary-button" onClick={() => void createGroup()}>Create share link <ArrowRight size={16} /></button>
                {groupLink && <div className="share-link-row"><input readOnly value={groupLink} /><button className="secondary-button" onClick={() => void navigator.clipboard.writeText(groupLink).then(() => setNotice("Link copied."))}><Copy size={15} /> Copy</button><button className="secondary-button" onClick={() => void mergeGroup()}>Merge picks</button></div>}
              </div>
              <div className="group-note"><ShieldCheck size={16} /><span>Every group item is checked against your diet, allergens, city and restaurant availability.</span></div>
            </section>
          )}
        </main>

        <aside className="cart-sidebar">
          <div className="cart-title-row"><div><div className="eyebrow">YOUR ORDER</div><h2>Cart <span>{cart.items.reduce((sum, item) => sum + item.quantity, 0)}</span></h2></div><div className="cart-bag"><ShoppingBag size={18} /></div></div>
          {cart.items.length > 0 ? (
            <>
              <div className="cart-restaurant"><span className="restaurant-logo"><ChefHat size={17} /></span><div><b>{cart.items[0]?.restaurant_id}</b><small>Single restaurant order</small></div><Check size={15} /></div>
              <div className="cart-lines">
                {cart.items.map((line) => <div className="cart-line" key={line.dish_id}>
                  <div className="dish-color-dot" />
                  <div className="cart-line-info"><b>{line.name}</b><span>{money(line.unit_price)} each</span>{line.allergens.length > 0 && <small>Contains: {line.allergens.join(", ")}</small>}</div>
                  <div className="quantity-control"><button aria-label={`Remove one ${line.name}`} onClick={() => void setQuantity(line, line.quantity - 1)}>{line.quantity === 1 ? <Trash2 size={12} /> : <Minus size={12} />}</button><span>{line.quantity}</span><button aria-label={`Add one ${line.name}`} onClick={() => void addOne(line)}><Plus size={12} /></button></div>
                </div>)}
              </div>
              <div className="cart-total"><span>Subtotal</span><b>{money(cart.subtotal)}</b></div>
              <div className="cart-delivery"><span>Delivery estimate</span><span>Calculated at preview</span></div>
              {preview ? (
                <div className="preview-card">
                  <div className="preview-header"><Check size={15} /><b>Preview ready</b><button onClick={() => setPreview(null)} aria-label="Close preview"><X size={14} /></button></div>
                  <div className="preview-detail"><span>{preview.restaurant.name}</span><b>{money(preview.subtotal)}</b></div>
                  <div className="preview-detail"><span>{preview.item_count} items · approx {preview.restaurant.eta_minutes} min</span><span>Delivery to {authUser.city}</span></div>
                  <div className="preview-confirm-copy">Review everything above. Your order will only be placed after you confirm.</div>
                  {highValueStep ? (
                    <div className="high-value-confirm"><b>One more confirmation</b><span>This order is above ₹2,000. Confirm again to place it.</span><button className="primary-button wide-button" disabled={busy} onClick={() => void placePreview(true)}>Yes, place this order</button></div>
                  ) : <button className="primary-button wide-button" disabled={busy} onClick={() => void placePreview(false)}>{preview.requires_high_value_confirmation ? "Review and continue" : "Yes, place this order"} <ArrowRight size={15} /></button>}
                </div>
              ) : <button className="primary-button wide-button checkout-button" disabled={busy} onClick={() => void createPreview()}>{busy ? <LoaderCircle className="spin" size={17} /> : null}Preview your order <ArrowRight size={16} /></button>}
              <div className="cart-safety"><ShieldCheck size={13} /> Allergens and diet are rechecked at checkout.</div>
            </>
          ) : (
            <div className="empty-cart">
              <div className="empty-cart-art"><ShoppingBag size={25} /></div>
              <b>Your cart is waiting</b>
              <p>Tell Genie what you’re craving. We’ll find something that fits.</p>
              <button className="text-button" onClick={() => setPage("genie")}>Start with Genie <ArrowRight size={14} /></button>
            </div>
          )}
          {selectedOrder && selectedOrderStatus && !["DELIVERED", "CANCELLED"].includes(selectedOrderStatus) && (
            <button className="live-order-card" onClick={() => setPage("orders")}><span className="live-pulse" /><div><small>ON ITS WAY</small><b>{selectedOrderStatus.replaceAll("_", " ")}</b></div><ArrowRight size={15} /></button>
          )}
          <div className="budget-hint"><span className="budget-icon"><Sparkles size={15} /></span><span><b>Your usual budget</b><small>{money(authUser.budget)} · Genie will keep it in mind</small></span></div>
        </aside>
      </div>
    </div>
  );
}

function ToolTrace({ calls }: { calls: ToolCall[] }): JSX.Element {
  const [open, setOpen] = useState(false);
  return (
    <div className="tool-trace">
      <button className="trace-toggle" onClick={() => setOpen(!open)}><span className="trace-icon"><AudioLines size={13} /></span>{calls.length} tool {calls.length === 1 ? "call" : "calls"}<ArrowDown className={open ? "rotated" : ""} size={12} /></button>
      {open && <div className="trace-list">{calls.map((call, index) => <div className="trace-item" key={`${call.name}-${index}`}><div><span className="trace-success"><Check size={11} /></span><b>{call.name}</b></div><pre>{JSON.stringify(call.result, null, 2)}</pre></div>)}</div>}
    </div>
  );
}

function OrderTracker({ order, status }: { order: Order; status: string }): JSX.Element {
  const activeIndex = STATUS_STEPS.indexOf(status);
  return (
    <div className="tracker-card">
      <div className="tracker-top"><div><span className="eyebrow">ORDER TRACKING</span><h3>Your food is on its way</h3><p>Order {order.id.slice(0, 8).toUpperCase()}</p></div><div className="tracker-plate"><Utensils size={23} /></div></div>
      <div className="status-timeline">{STATUS_STEPS.map((step, index) => <div className={`status-step ${index <= activeIndex ? "done" : ""} ${index === activeIndex ? "current" : ""}`} key={step}><div className="status-node">{index < activeIndex ? <Check size={12} /> : <span />}</div><div><b>{step.replaceAll("_", " ")}</b><small>{index === activeIndex ? "Current status" : index < activeIndex ? "Complete" : "Up next"}</small></div></div>)}</div>
      <div className="tracker-footer"><span><Clock3 size={14} /> Status updates live</span><span>{money(order.total)}</span></div>
    </div>
  );
}

function EmptyState({ icon, title, text, action }: { icon: JSX.Element; title: string; text: string; action: () => void }): JSX.Element {
  return <div className="empty-state"><div>{icon}</div><h3>{title}</h3><p>{text}</p><button className="secondary-button" onClick={action}>Explore food <ArrowRight size={14} /></button></div>;
}

function GroupGuest({
  token,
  name,
  setName,
  quantity,
  setQuantity,
  query,
  setQuery,
  items,
  setItems,
  onExit,
}: {
  token: string;
  name: string;
  setName: (value: string) => void;
  quantity: string;
  setQuantity: (value: string) => void;
  query: string;
  setQuery: (value: string) => void;
  items: Array<{ participant_name: string; dish_id: string; name: string; quantity: number; price: number }>;
  setItems: (value: Array<{ participant_name: string; dish_id: string; name: string; quantity: number; price: number }>) => void;
  onExit: () => void;
}): JSX.Element {
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);
  const [dishes, setDishes] = useState<Array<{ id: string; name: string; restaurant_id: string; restaurant_name?: string; price: number; spice_level: number }>>([]);
  const load = useCallback(async () => {
    try {
      const result = await api<{ items: typeof items }>(`/api/groups/${token}`);
      setItems(result.items);
    } catch (caught) {
      setMessage(explain(caught));
    }
  }, [token, setItems]);
  const search = useCallback(async (term = "") => {
    try {
      const result = await api<{ dishes: typeof dishes }>(`/api/groups/${token}/search?query=${encodeURIComponent(term)}`);
      setDishes(result.dishes);
    } catch (caught) {
      setMessage(explain(caught));
    }
  }, [token]);
  useEffect(() => { void load(); void search(); }, [load, search]);
  const submitSearch = async (event: FormEvent): Promise<void> => {
    event.preventDefault();
    await search(query);
  };
  const add = async (dishId: string): Promise<void> => {
    setLoading(true);
    try {
      const result = await api<{ items: typeof items }>(`/api/groups/${token}/items?participant_name=${encodeURIComponent(name || "Guest")}`, {
        method: "POST",
        body: JSON.stringify({ dish_id: dishId, quantity: Number(quantity) }),
      });
      setItems(result.items);
      setMessage("Added to the group order. The host will review everything before checkout.");
    } catch (caught) {
      setMessage(explain(caught));
    } finally {
      setLoading(false);
    }
  };
  return (
    <main className="guest-page">
      <div className="guest-card">
        <button className="text-button" onClick={onExit}><ArrowLeft size={15} /> Back to Twiggy</button>
        <div className="brand-mark"><Utensils size={19} /></div>
        <div className="eyebrow">A GROUP MEAL, MADE EASY</div>
        <h1>Add your picks</h1>
        <p>Choose an item from the menu and the host will review the combined order.</p>
        <form className="auth-form" onSubmit={(event) => void submitSearch(event)}>
          <label>Your name<input required value={name} onChange={(event) => setName(event.target.value)} placeholder="Name for this order" /></label>
          <label>Search the menu<input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Try dosa, biryani, or dessert" /></label>
          <label>Quantity<input type="number" min="1" max="30" value={quantity} onChange={(event) => setQuantity(event.target.value)} /></label>
          {message && <div className="form-hint">{message}</div>}
          <button className="secondary-button wide-button">Search menu <ArrowRight size={15} /></button>
        </form>
        <div className="group-menu-results">{dishes.map((dish) => <div className="group-menu-item" key={dish.id}><span className="dish-color-dot" /><div><b>{dish.name}</b><small>{dish.restaurant_name} · spice {dish.spice_level}/5</small></div><strong>{money(dish.price)}</strong><button className="add-group-item" disabled={loading} onClick={() => void add(dish.id)} aria-label={`Add ${dish.name}`}><Plus size={15} /></button></div>)}</div>
        <div className="group-guest-list"><b>Current picks</b>{items.length === 0 ? <span>No items added yet.</span> : items.map((item, index) => <div key={`${item.dish_id}-${index}`}><span>{item.participant_name} · {item.name} × {item.quantity}</span><b>{money(item.price * item.quantity)}</b></div>)}</div>
        <div className="guest-safety"><ShieldCheck size={14} /> The host's food restrictions are checked before items are accepted.</div>
      </div>
    </main>
  );
}

export default App;

