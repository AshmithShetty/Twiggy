import { FormEvent, Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  AudioLines,
  Check,
  ChefHat,
  Compass,
  CircleHelp,
  Clock3,
  Copy,
  Eye,
  EyeOff,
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
import { Discover, type DiscoverDish } from "./Discover";
import { SelectField } from "./SelectField";

type User = {
  id: string;
  email: string;
  name: string;
  city: string;
  diet: string;
  allergens: string[];
  budget: number;
  address: string;
  latitude: number | null;
  longitude: number | null;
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
  restaurant_name?: string | null;
  revision: number;
  items: CartLine[];
  subtotal: number;
  max_total?: number | null;
};

type Preview = {
  confirmation_id: string;
  session_id?: string | null;
  expires_at: string;
  subtotal: number;
  item_count: number;
  requires_high_value_confirmation: boolean;
  message: string;
  cart: Cart;
  restaurant: { name: string; eta_minutes: number; distance_km?: number };
  delivery_address: string;
};

type DishRecommendation = { id: string; name: string; restaurant_id: string; restaurant_name: string; price: number; eta_minutes: number; spice_level: number; allergens: string[]; veg_type: string };
type ChatTurn = { role: "user" | "assistant"; content: string; toolCalls?: ToolCall[]; recommendations?: DishRecommendation[]; choices?: string[] };
type ToolCall = { name: string; arguments: Record<string, unknown>; result: unknown };
type Conversation = { id: string; title: string; updated_at: string };
type ConversationDetail = { id: string; messages: Array<{ role: "user" | "assistant"; content: string; tool_calls?: ToolCall[]; recommendations?: DishRecommendation[]; choices?: string[] }>; preview: Preview | null };
type UndoState = { before: Cart; expectedRevision: number; sessionId: string | null; expiresAt: number };
type Order = { id: string; status: string; total: number; restaurant_id: string; created_at: string };
type Suggestions = { time_of_day: string; suggested_cuisines: string[]; weather: { temperature_2m?: number } | null; message: string };
type Page = "discover" | "genie" | "orders" | "profile" | "group";
type AuthResponse = { access_token: string; user: User };

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS = ["veg", "jain", "eggetarian", "nonveg"];
const CITY_OPTIONS = CITIES.map((city) => ({ value: city, label: city }));
const DIET_OPTIONS = DIETS.map((diet) => ({ value: diet, label: diet === "nonveg" ? "Non-veg" : diet[0].toUpperCase() + diet.slice(1) }));
const STATUS_STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const LocationPicker = lazy(() => import("./LocationPicker").then((module) => ({ default: module.LocationPicker })));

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
    () => window.localStorage.getItem("twiggy-genie-auto-voice") === "true",
  );
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewSessionId, setPreviewSessionId] = useState<string | null>(null);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [showConversations, setShowConversations] = useState(false);
  const [progress, setProgress] = useState("");
  const [retryMessage, setRetryMessage] = useState("");
  const [undoState, setUndoState] = useState<UndoState | null>(null);
  const [highValueStep, setHighValueStep] = useState(false);
  const [orders, setOrders] = useState<Order[]>([]);
  const [selectedOrder, setSelectedOrder] = useState<Order | null>(null);
  const [liveStatus, setLiveStatus] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestions | null>(null);
  const [groupLink, setGroupLink] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [authMode, setAuthMode] = useState<"login" | "signup">("login");
  const [showPassword, setShowPassword] = useState(false);
  const [authForm, setAuthForm] = useState({
    email: "",
    password: "",
    name: "",
    city: "Bengaluru",
    diet: "veg",
    allergens: "",
    budget: "500",
    address: "",
    latitude: null as number | null,
    longitude: null as number | null,
  });
  const [profileForm, setProfileForm] = useState({ city: "Bengaluru", diet: "veg", allergens: "", budget: "500", address: "", latitude: null as number | null, longitude: null as number | null });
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
  const announcedOrderStatus = useRef<Map<string, string>>(new Map());

  const loadConversations = useCallback(async (resumeLatest = false): Promise<void> => {
    const recent = await api<Conversation[]>("/api/chat/sessions");
    setConversations(recent);
    if (!resumeLatest) return;
    if (recent.length > 0) {
      const detail = await api<ConversationDetail>(`/api/chat/sessions/${recent[0].id}`);
      setSessionId(detail.id);
      setTurns(detail.messages.map((item) => ({ role: item.role, content: item.content, toolCalls: item.tool_calls, recommendations: item.recommendations, choices: item.choices })));
      setPreview(detail.preview);
      setPreviewSessionId(detail.preview?.session_id ?? detail.id);
    }
    const active = await api<Preview | null>("/api/orders/preview/current");
    if (active) {
      setPreview(active);
      setPreviewSessionId(active.session_id ?? null);
    }
  }, []);

  const openConversation = async (id: string): Promise<void> => {
    if (busy) return;
    try {
      const detail = await api<ConversationDetail>(`/api/chat/sessions/${id}`);
      setSessionId(detail.id);
      setTurns(detail.messages.map((item) => ({ role: item.role, content: item.content, toolCalls: item.tool_calls, recommendations: item.recommendations, choices: item.choices })));
      setPreview(detail.preview);
      setPreviewSessionId(detail.preview?.session_id ?? detail.id);
      setUndoState(null);
      setRetryMessage("");
      setShowConversations(false);
    } catch (caught) {
      setError(explain(caught));
    }
  };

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
          latitude: user.latitude,
          longitude: user.longitude,
        });
        await Promise.all([refreshCart(), refreshOrders(), loadSuggestions(), loadConversations(true)]);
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

  const activeOrderIds = useMemo(
    () => orders.filter((order) => !["DELIVERED", "CANCELLED"].includes(order.status)).map((order) => order.id).sort().join(","),
    [orders],
  );

  useEffect(() => {
    if (!activeOrderIds || !getToken()) return;
    const controllers: AbortController[] = [];
    for (const orderId of activeOrderIds.split(",")) {
      const order = orders.find((item) => item.id === orderId);
      if (!order) continue;
      const controller = new AbortController();
      controllers.push(controller);
      if (!announcedOrderStatus.current.has(orderId)) announcedOrderStatus.current.set(orderId, order.status);
      const watch = async (): Promise<void> => {
        try {
          const headers = new Headers({ Authorization: `Bearer ${getToken()}` });
          const response = await fetch(apiUrl(`/api/orders/${orderId}/events`), { headers, signal: controller.signal });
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
              if (selectedOrder?.id === orderId) setLiveStatus(event.status);
              setOrders((current) => current.map((item) => item.id === orderId ? { ...item, status: event.status } : item));
              if (announcedOrderStatus.current.get(orderId) !== event.status) {
                announcedOrderStatus.current.set(orderId, event.status);
                setTurns((current) => [...current, {
                  role: "assistant",
                  content: `Order ${orderId.slice(0, 8).toUpperCase()} update: ${event.status.replaceAll("_", " ")}.`,
                }]);
              }
            }
          }
        } catch {
          if (!controller.signal.aborted && selectedOrder?.id === orderId) setLiveStatus(order.status);
        }
      };
      void watch();
    }
    return () => controllers.forEach((controller) => controller.abort());
  }, [activeOrderIds, selectedOrder?.id]);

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
      setSelectedOrder((current) => current ?? response.find((item) => !["DELIVERED", "CANCELLED"].includes(item.status)) ?? null);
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
        latitude: response.user.latitude,
        longitude: response.user.longitude,
      });
      await Promise.all([refreshCart(), refreshOrders(), loadSuggestions(), loadConversations(true)]);
      if (!(await api<Conversation[]>("/api/chat/sessions")).length) {
        setTurns([{ role: "assistant", content: `Welcome, ${response.user.name}. What are you craving today?` }]);
      }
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
    setConversations([]);
    setPreview(null);
    setUndoState(null);
    setRetryMessage("");
  };

  const sendMessage = async (event?: FormEvent, selected?: string): Promise<void> => {
    event?.preventDefault();
    const message = (selected ?? draft).trim();
    if (!message || busy) return;
    const beforeCart = cart;
    setDraft("");
    setError("");
    setRetryMessage("");
    setProgress("Understanding your request");
    setTurns((current) => [...current, { role: "user", content: message }, { role: "assistant", content: "", toolCalls: [] }]);
    setBusy(true);
    let streamedTools: ToolCall[] = [];
    let cartChanged = false;
    let streamSessionId = sessionId;
    try {
      const responseData: { current: {
        session_id: string;
        reply: string;
        tool_calls: ToolCall[];
        cart: Cart;
        preview?: Preview | null;
        recommendations?: DishRecommendation[];
        choices?: string[];
        needs_second_confirmation?: boolean;
        order?: Order;
      } | null } = { current: null };
      await streamApi("/api/chat/stream", { session_id: sessionId, message }, (event) => {
        if (event.type === "session") {
          streamSessionId = String(event.session_id ?? "") || sessionId;
        } else if (event.type === "stage") {
          setProgress(String(event.label ?? "Working on your request"));
        } else if (event.type === "tool") {
          const call = event as unknown as ToolCall;
          streamedTools = [...streamedTools, call];
          const result = call.result as Record<string, unknown> | null;
          if (result && typeof result.revision === "number" && Array.isArray(result.items) && ["add_to_cart", "update_cart_item", "remove_from_cart", "view_cart"].includes(call.name)) {
            setCart(result as unknown as Cart);
            if (call.name !== "view_cart") {
              cartChanged = true;
              setPreview(null);
              setUndoState({ before: beforeCart, expectedRevision: result.revision as number, sessionId: streamSessionId, expiresAt: Date.now() + 5 * 60_000 });
            }
          }
          if (call.name === "preview_order" && result && typeof result.confirmation_id === "string") {
            setPreview(result as unknown as Preview);
            setPreviewSessionId(sessionId);
            setHighValueStep(false);
          }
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
      setPreview(response.preview ?? null);
      setPreviewSessionId(response.preview ? response.session_id : null);
      setHighValueStep(Boolean(response.needs_second_confirmation));
      if (cartChanged && !response.order) {
        setUndoState({ before: beforeCart, expectedRevision: response.cart.revision, sessionId: response.session_id, expiresAt: Date.now() + 5 * 60_000 });
      }
      if (response.order) {
        setUndoState(null);
        setOrders((current) => [response.order!, ...current.filter((item) => item.id !== response.order!.id)]);
        setSelectedOrder(response.order);
      }
      setTurns((current) => {
        const next = [...current];
        const last = next[next.length - 1];
        if (last?.role === "assistant") next[next.length - 1] = { ...last, content: response.reply, toolCalls: response.tool_calls, recommendations: response.recommendations, choices: response.choices };
        return next;
      });
      void loadConversations().catch(() => {});
      if (autoVoiceRef.current) {
        speechTimer.current = window.setTimeout(() => speak(response.reply), 0);
      }
    } catch (caught) {
      const changed = cartChanged || streamedTools.some((call) => ["add_to_cart", "update_cart_item", "remove_from_cart"].includes(call.name) && !(call.result as Record<string, unknown>)?.error);
      setError(changed ? "The reply was interrupted after a cart action. Review your cart before sending another request." : explain(caught));
      if (!changed) setRetryMessage(message);
      else {
        setSessionId(streamSessionId);
        void refreshCart();
      }
      setTurns((current) => {
        const next = [...current];
        const last = next[next.length - 1];
        const content = changed ? "The reply stopped after a cart action. Please review your cart." : `I couldn't complete that request: ${explain(caught)}`;
        if (last?.role === "assistant" && !last.content) next[next.length - 1] = { ...last, content };
        else next.push({ role: "assistant", content });
        return next;
      });
    } finally {
      setBusy(false);
      setProgress("");
    }
  };

  const addOne = async (line: CartLine): Promise<void> => {
    try {
      const before = cart;
      const updated = await api<Cart>("/api/cart/items", { method: "POST", body: JSON.stringify({ dish_id: line.dish_id, quantity: 1, session_id: sessionId }) });
      setCart(updated);
      setUndoState({ before, expectedRevision: updated.revision, sessionId, expiresAt: Date.now() + 5 * 60_000 });
      setPreview(null);
    } catch (caught) {
      setError(explain(caught));
    }
  };

  const setQuantity = async (line: CartLine, quantity: number): Promise<void> => {
    try {
      const before = cart;
      let updated: Cart;
      if (quantity < 1) {
        updated = await api<Cart>(`/api/cart/items/${line.dish_id}`, { method: "DELETE" });
      } else {
        updated = await api<Cart>(`/api/cart/items/${line.dish_id}`, { method: "PUT", body: JSON.stringify({ quantity, session_id: sessionId }) });
      }
      setCart(updated);
      setUndoState({ before, expectedRevision: updated.revision, sessionId, expiresAt: Date.now() + 5 * 60_000 });
      setPreview(null);
    } catch (caught) {
      setError(explain(caught));
    }
  };

  const addRecommendation = async (dish: DishRecommendation): Promise<void> => {
    if (busy) return;
    setBusy(true);
    try {
      const before = cart;
      const updated = await api<Cart>("/api/cart/items", { method: "POST", body: JSON.stringify({ dish_id: dish.id, quantity: 1, session_id: sessionId }) });
      setCart(updated);
      setUndoState({ before, expectedRevision: updated.revision, sessionId, expiresAt: Date.now() + 5 * 60_000 });
      setPreview(null);
      const result = await api<Preview>("/api/orders/preview", { method: "POST", body: JSON.stringify({ session_id: sessionId }) });
      setPreview(result);
      setPreviewSessionId(sessionId);
      setHighValueStep(false);
      setNotice(`${dish.name} added. Review the order preview before placing it.`);
    } catch (caught) {
      setError(explain(caught));
    } finally {
      setBusy(false);
    }
  };

  const addDiscoverDish = async (dish: DiscoverDish): Promise<void> => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const before = cart;
      const updated = await api<Cart>("/api/cart/items", { method: "POST", body: JSON.stringify({ dish_id: dish.id, quantity: 1, session_id: sessionId }) });
      setCart(updated);
      setUndoState({ before, expectedRevision: updated.revision, sessionId, expiresAt: Date.now() + 5 * 60_000 });
      setPreview(null);
      setPreviewSessionId(null);
      setNotice(`${dish.name} added to your cart.`);
    } catch (caught) {
      setError(explain(caught));
    } finally {
      setBusy(false);
    }
  };

  const undoCartEdit = async (): Promise<void> => {
    if (!undoState || busy) return;
    if (Date.now() >= undoState.expiresAt) {
      setUndoState(null);
      setError("Undo expired. Review your cart before editing it again.");
      return;
    }
    setBusy(true);
    try {
      const restored = await api<Cart>("/api/cart/restore", {
        method: "POST",
        body: JSON.stringify({
          expected_revision: undoState.expectedRevision,
          items: undoState.before.items.map((item) => ({ dish_id: item.dish_id, quantity: item.quantity })),
          session_id: undoState.sessionId,
        }),
      });
      setCart(restored);
      setPreview(null);
      setUndoState(null);
      setNotice("Cart edit undone. Review the cart before ordering.");
    } catch (caught) {
      setUndoState(null);
      setError(explain(caught));
      void refreshCart();
    } finally {
      setBusy(false);
    }
  };

  const createPreview = async (): Promise<void> => {
    setBusy(true);
    try {
      const result = await api<Preview>("/api/orders/preview", { method: "POST", body: JSON.stringify({ session_id: sessionId }) });
      setPreview(result);
      setPreviewSessionId(sessionId);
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
          session_id: previewSessionId,
        }),
      });
      setPreview(null);
      setPreviewSessionId(null);
      setUndoState(null);
      setHighValueStep(false);
      setNotice("Order placed. You can follow its status here.");
      setOrders((current) => [result, ...current.filter((item) => item.id !== result.id)]);
      setSelectedOrder(result);
      setTurns((current) => [...current, { role: "user", content: "Yes, place this order." }, { role: "assistant", content: `Order placed. Your order number is ${result.id}. Current status: ${result.status}.` }]);
      await refreshCart();
      void loadConversations().catch(() => {});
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
          latitude: profileForm.latitude,
          longitude: profileForm.longitude,
        }),
      });
      setAuthUser(user);
      setPreview(null);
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
            <button className="text-button auth-switch" onClick={() => { setShowPassword(false); setAuthMode(authMode === "login" ? "signup" : "login"); }}>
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
                    <SelectField label="City" value={authForm.city} options={CITY_OPTIONS} onChange={(city) => setAuthForm((current) => ({ ...current, city, address: "", latitude: null, longitude: null }))} />
                    <SelectField label="Diet" value={authForm.diet} options={DIET_OPTIONS} onChange={(diet) => setAuthForm((current) => ({ ...current, diet }))} />
                  </div>
                  <label>Allergens <span className="label-optional">comma separated</span><input placeholder="peanut, dairy" value={authForm.allergens} onChange={(event) => setAuthForm({ ...authForm, allergens: event.target.value })} /></label>
                  <div className="form-grid">
                    <label>Default budget<input type="number" min="1" value={authForm.budget} onChange={(event) => setAuthForm({ ...authForm, budget: event.target.value })} /></label>
                  </div>
                  <Suspense fallback={<p className="location-help">Loading the delivery map...</p>}><LocationPicker city={authForm.city} latitude={authForm.latitude} longitude={authForm.longitude} onSelect={(location) => setAuthForm((current) => ({ ...current, ...location }))} /></Suspense>
                  <label>Delivery address and flat or landmark<input required placeholder="Choose a pin or enter an address" value={authForm.address} onChange={(event) => setAuthForm((current) => ({ ...current, address: event.target.value, latitude: event.target.value.startsWith(current.address) ? current.latitude : null, longitude: event.target.value.startsWith(current.address) ? current.longitude : null }))} /></label>
                </>
              )}
              <label>Email address<input required type="email" autoComplete="email" value={authForm.email} onChange={(event) => setAuthForm({ ...authForm, email: event.target.value })} /></label>
              <label>Password<div className="password-input"><input required type={showPassword ? "text" : "password"} minLength={authMode === "signup" ? 10 : 1} autoComplete={authMode === "signup" ? "new-password" : "current-password"} value={authForm.password} onChange={(event) => setAuthForm({ ...authForm, password: event.target.value })} /><button type="button" className="password-toggle" aria-label={showPassword ? "Hide password" : "Show password"} aria-pressed={showPassword} title={showPassword ? "Hide password" : "Show password"} onClick={() => setShowPassword((visible) => !visible)}>{showPassword ? <EyeOff size={18} /> : <Eye size={18} />}</button></div></label>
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
        <button type="button" className="top-location" onClick={() => setPage("profile")} title="Change delivery location"><MapPin size={15} /><span>Delivering to</span><b>{authUser.city}</b><ArrowDown size={13} /></button>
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
          <button className={`nav-item ${page === "discover" ? "active" : ""}`} onClick={() => setPage("discover")}><Compass size={17} /> Discover</button>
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
          {page === "discover" && <Discover profile={authUser} sessionId={sessionId} cartCount={cart.items.reduce((sum, item) => sum + item.quantity, 0)} cartSubtotal={cart.subtotal} busy={busy} undoAvailable={undoState !== null} onUndo={() => void undoCartEdit()} onAdd={addDiscoverDish} onReviewCart={() => { setPage("genie"); void createPreview(); }} onAskGenie={() => setPage("genie")} onChangeLocation={() => setPage("profile")} />}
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
                <div className="chat-toolbar"><span><span className="online-dot" /> GENIE IS HERE</span><div className="chat-toolbar-actions"><button className="text-button" onClick={() => setShowConversations((current) => !current)}><MessageCircle size={14} /> Recent conversations</button><button className="text-button" onClick={() => { setTurns([{ role: "assistant", content: "Hi, I’m Genie. Tell me what you’re in the mood for." }]); setSessionId(null); setShowConversations(false); setRetryMessage(""); }}><Plus size={14} /> New conversation</button></div></div>
                {showConversations && <div className="conversation-list" aria-label="Recent conversations">
                  {conversations.length ? conversations.map((conversation) => <button type="button" className={sessionId === conversation.id ? "active" : ""} key={conversation.id} onClick={() => void openConversation(conversation.id)} disabled={busy}><span>{conversation.title}</span><small>{new Date(conversation.updated_at).toLocaleDateString()}</small></button>) : <p>No saved conversations yet.</p>}
                </div>}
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
                          <div className="typing-bubble" role="status" aria-label={progress || "Genie is thinking"}><i /><i /><i /><span>{progress || "Working on your request"}</span></div>
                        )}
                        {turn.toolCalls && turn.toolCalls.length > 0 && <ToolTrace calls={turn.toolCalls} />}
                        {turn.role === "assistant" && Boolean(turn.recommendations?.length) && <DishCards dishes={turn.recommendations!} busy={busy} onAdd={(dish) => void addRecommendation(dish)} />}
                        {turn.role === "assistant" && Boolean(turn.choices?.length) && index === turns.length - 1 && <div className="clarifying-choices" aria-label="Quick replies">{turn.choices!.map((choice) => <button type="button" key={choice} disabled={busy} onClick={() => void sendMessage(undefined, choice)}>{choice}</button>)}</div>}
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
                  {preview && <div className="chat-preview"><PreviewSummary preview={preview} busy={busy} highValueStep={highValueStep} onConfirm={() => { if (preview.requires_high_value_confirmation && !highValueStep) setHighValueStep(true); else void placePreview(highValueStep); }} onRefresh={() => void createPreview()} /></div>}
                  {undoState && <button type="button" className="undo-button" disabled={busy} onClick={() => void undoCartEdit()}>Undo last cart edit</button>}
                  {retryMessage && <button type="button" className="retry-button" disabled={busy} onClick={() => void sendMessage(undefined, retryMessage)}>Retry request</button>}
                  <div ref={chatEndRef} />
                </div>
                {busy && progress && <div className="progress-indicator" role="status">{progress}</div>}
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
                  <SelectField label="Delivery city" value={profileForm.city} options={CITY_OPTIONS} onChange={(city) => setProfileForm((current) => ({ ...current, city, address: "", latitude: null, longitude: null }))} />
                  <SelectField label="Dietary preference" value={profileForm.diet} options={DIET_OPTIONS} onChange={(diet) => setProfileForm((current) => ({ ...current, diet }))} />
                  <label>Allergens <span className="label-optional">comma separated</span><input value={profileForm.allergens} onChange={(event) => setProfileForm({ ...profileForm, allergens: event.target.value })} placeholder="peanut, dairy" /></label>
                  <label>Default budget <span className="label-optional">INR</span><input type="number" min="1" value={profileForm.budget} onChange={(event) => setProfileForm({ ...profileForm, budget: event.target.value })} /></label>
                  <div className="full-span"><Suspense fallback={<p className="location-help">Loading the delivery map...</p>}><LocationPicker city={profileForm.city} latitude={profileForm.latitude} longitude={profileForm.longitude} onSelect={(location) => setProfileForm((current) => ({ ...current, ...location }))} /></Suspense></div>
                  <label className="full-span">Delivery address and flat or landmark<input required value={profileForm.address} onChange={(event) => setProfileForm((current) => ({ ...current, address: event.target.value, latitude: event.target.value.startsWith(current.address) ? current.latitude : null, longitude: event.target.value.startsWith(current.address) ? current.longitude : null }))} placeholder="Choose a pin or enter an address" /></label>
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
              <div className="cart-restaurant"><span className="restaurant-logo"><ChefHat size={17} /></span><div><b>{cart.restaurant_name ?? cart.items[0]?.restaurant_id}</b><small>Single restaurant order</small></div><Check size={15} /></div>
              <div className="cart-lines">
                {cart.items.map((line) => <div className="cart-line" key={line.dish_id}>
                  <div className="dish-color-dot" />
                  <div className="cart-line-info"><b>{line.name}</b><span>{money(line.unit_price)} each</span>{line.allergens.length > 0 && <small>Contains: {line.allergens.join(", ")}</small>}</div>
                  <div className="quantity-control"><button aria-label={`Remove one ${line.name}`} onClick={() => void setQuantity(line, line.quantity - 1)}>{line.quantity === 1 ? <Trash2 size={12} /> : <Minus size={12} />}</button><span>{line.quantity}</span><button aria-label={`Add one ${line.name}`} onClick={() => void addOne(line)}><Plus size={12} /></button></div>
                </div>)}
              </div>
              <div className="cart-total"><span>Subtotal</span><b>{money(cart.subtotal)}</b></div>
              {undoState && <button type="button" className="undo-button" disabled={busy} onClick={() => void undoCartEdit()}>Undo last cart edit</button>}
              <div className="cart-delivery"><span>Delivery estimate</span><span>Calculated at preview</span></div>
              {preview ? (
                <PreviewSummary preview={preview} busy={busy} highValueStep={highValueStep} onConfirm={() => { if (preview.requires_high_value_confirmation && !highValueStep) setHighValueStep(true); else void placePreview(highValueStep); }} onRefresh={() => void createPreview()} />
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
          {undoState && <button type="button" className="undo-button sidebar-undo" disabled={busy} onClick={() => void undoCartEdit()}>Undo last cart edit</button>}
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

function DishCards({ dishes, busy, onAdd }: { dishes: DishRecommendation[]; busy: boolean; onAdd: (dish: DishRecommendation) => void }): JSX.Element {
  return <div className="dish-cards" aria-label="Recommended dishes">{dishes.slice(0, 3).map((dish) => <article className="dish-card" key={dish.id}>
    <div className="dish-card-heading"><b>{dish.name}</b><span>{money(dish.price)}</span></div>
    <p>{dish.restaurant_name}</p>
    <div className="dish-card-facts"><span>Approx {dish.eta_minutes} min</span><span>Spice {dish.spice_level}/5</span><span>{dish.veg_type}</span></div>
    <small>Listed allergens: {dish.allergens?.length ? dish.allergens.join(", ") : "none"}</small>
    <button type="button" className="secondary-button" disabled={busy} onClick={() => onAdd(dish)}><Plus size={13} /> Add to cart</button>
  </article>)}</div>;
}

function PreviewSummary({ preview, busy, highValueStep, onConfirm, onRefresh }: {
  preview: Preview;
  busy: boolean;
  highValueStep: boolean;
  onConfirm: () => void;
  onRefresh: () => void;
}): JSX.Element {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const remaining = Math.max(0, Math.ceil((new Date(preview.expires_at).getTime() - now) / 1000));
  const expired = remaining <= 0;
  return <div className="preview-card">
    <div className="preview-header"><Check size={15} /><b>Order preview</b><span>{expired ? "Expired" : `Expires in ${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, "0")}`}</span></div>
    <div className="preview-restaurant-name">{preview.restaurant.name}</div>
    <div className="preview-lines">{preview.cart.items.map((line) => <div key={line.dish_id}><span>{line.quantity} × {line.name}</span><b>{money(line.line_total)}</b></div>)}</div>
    <div className="preview-total"><span>Total</span><b>{money(preview.subtotal)}</b></div>
    <div className="preview-meta"><span>Delivery address</span><b>{preview.delivery_address}</b></div>
    <div className="preview-meta"><span>Estimated delivery</span><b>{preview.restaurant.eta_minutes} min{preview.restaurant.distance_km != null ? ` · ${preview.restaurant.distance_km} km` : ""}</b></div>
    {highValueStep && <p className="high-value-message">This order is above ₹2,000. Confirm once more to place it.</p>}
    {expired ? <button type="button" className="primary-button wide-button" disabled={busy} onClick={onRefresh}>Refresh preview</button> :
      <button type="button" className="primary-button wide-button" disabled={busy} onClick={onConfirm}>{preview.requires_high_value_confirmation && !highValueStep ? "Review and continue" : "Yes, place this order"} <ArrowRight size={15} /></button>}
  </div>;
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

