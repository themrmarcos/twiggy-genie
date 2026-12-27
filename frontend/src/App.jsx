import { useEffect, useRef, useState } from "react";
import "./App.css";

const API = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8003").replace(/\/$/, "");

// Format tool responses only for display. Raw content remains in chat history.
function parseToolResponse(content) {
  if (content && typeof content === "object") return { data: content, tail: "" };
  if (typeof content !== "string") return null;
  const source = content.trim().replace(/^\x60\x60\x60(?:json)?\s*/i, "");
  if (!source.startsWith("{")) return null;
  let depth = 0, quoted = false, escaped = false;
  for (let i = 0; i < source.length; i++) {
    const ch = source[i];
    if (quoted) {
      if (escaped) escaped = false;
      else if (ch === "\\") escaped = true;
      else if (ch === '"') quoted = false;
    } else if (ch === '"') quoted = true;
    else if (ch === "{") depth++;
    else if (ch === "}" && --depth === 0) {
      try {
        const data = JSON.parse(source.slice(0, i + 1));
        return { data, tail: source.slice(i + 1).trim().replace(/^\x60\x60\x60\s*/, "") };
      } catch { return null; }
    }
  }
  return null;
}

const readable = (value) => String(value ?? "").replaceAll("_", " ");
const money = (value) => value == null ? "—" : "₹" + Number(value).toLocaleString("en-IN");

function DishResults({ data, onChoose }) {
  const list = data.recommendations ?? data.menu;
  const filters = data.filters ?? {};
  const isRecommendation = Array.isArray(data.recommendations);
  const diet = filters.requested_diet ?? data.applied_request_diet ?? filters.customer_diet ?? data.customer_diet;
  const maxPrice = filters.max_dish_price ?? data.max_price;
  const excluded = filters.blocked_allergens ?? (data.applied_allergy ? [data.applied_allergy] : []);
  return (
    <div className="result-view">
      <h3>{isRecommendation ? "Recommended for you" : (data.restaurant || "Restaurant menu")}</h3>
      <p className="result-subtitle">{list.length} {list.length === 1 ? "dish" : "dishes"} found</p>
      <div className="result-tags">
        {diet && <span>{diet.toLowerCase() === "jain" ? "Jain-friendly" : readable(diet)}</span>}
        {maxPrice != null && <span>Up to {money(maxPrice)}</span>}
        {excluded.length > 0 && <span>Excludes: {excluded.map(readable).join(", ")}</span>}
        {filters.open_restaurants_only && <span>Open restaurants</span>}
        {filters.meal_period && <span>{readable(filters.meal_period)} suggestions</span>}
      </div>
      {!list.length && <p>No matching dishes. Try a different dish, cuisine or budget; allergy restrictions remain active.</p>}
      <div className="dish-results">
        {list.map((dish, index) => (
          <article className="dish-result" key={dish.id ?? index}>
            <div className="dish-top">
              <div><strong>{dish.name}</strong><small>{dish.restaurant || data.restaurant}</small></div>
              <b className="dish-price">{money(dish.price)}</b>
            </div>
            <div className="dish-meta">
              {dish.rating != null && <span className="dish-rating">★ {dish.rating}/5</span>}
              {dish.veg_type && <span>{dish.veg_type === "veg" ? "Vegetarian" : readable(dish.veg_type)}</span>}
              {dish.jain_friendly === true && <span>Jain-friendly</span>}
              {dish.spice_level != null && <span>Spice: {dish.spice_level}/5</span>}
              {dish.eta_minutes != null && <span>Est. {dish.eta_minutes} min</span>}
            </div>
            <div className="dish-allergens">
              {Array.isArray(dish.allergens) && (dish.allergens.length
                ? "Listed allergens: " + dish.allergens.map(readable).join(", ")
                : "No allergens listed in dataset")}
            </div>
            <div className="dish-bottom">
              <small>Dish ID: {dish.id}</small>
              {dish.id && <button type="button" onClick={() => onChoose("Add " + (dish.quantity || 1) + " " + dish.id + " (" + dish.name + ")" + (dish.restaurant || data.restaurant ? " from " + (dish.restaurant || data.restaurant) : "") + " to my cart")}>Select dish →</button>}
            </div>
          </article>
        ))}
      </div>
      {list.length > 0 && <small className="result-note">Select a dish to prepare a chat request. Review it and press Send. Allergen information comes from the demo dataset.</small>}
    </div>
  );
}

function OrderResult({ data, tail, onChoose }) {
  const isPreview = data.status === "PENDING_CONFIRMATION" || (data.expires_in_minutes != null && data.confirmation_id && !data.status);
  const isCart = !data.confirmation_id && !data.order_id && data.budget != null;
  const title = isPreview ? "Review your order" : isCart ? "Your cart" : (data.message || "Order details");
  return (
    <div className="result-view">
      <h3>{title}</h3>
      {data.status && <span className="result-status">{readable(data.status)}</span>}
      {Array.isArray(data.items) && <div className="result-lines">
        {!data.items.length && <p>Your cart is empty.</p>}
        {data.items.map((item, i) => <div className="result-line" key={item.dish_id || i}>
          <span>{item.name || item.dish_id} × {item.quantity}</span>
          <strong>{money(item.subtotal ?? (item.quantity != null && (item.unit_price ?? item.price) != null ? item.quantity * (item.unit_price ?? item.price) : null))}</strong>
        </div>)}
      </div>}
      {["subtotal", "delivery_fee", "total", "budget", "remaining_budget"].map(key =>
        data[key] != null && <div className={"result-line " + (key === "total" ? "result-total" : "")} key={key}>
          <span>{readable(key)}</span><strong>{money(data[key])}</strong>
        </div>
      )}
      {data.order_id && <p className="result-id">Order ID: {data.order_id}</p>}
      {data.confirmation_id && <p className="result-id">Confirmation ID: {data.confirmation_id}</p>}
      {data.eta_minutes != null && <p>Estimated delivery: {data.eta_minutes} min ({readable(data.eta_basis)})</p>}
      {data.requires_additional_confirmation && <p>Orders above ₹2,000 need an additional confirmation.</p>}
      {data.expires_in_minutes != null && <p>Confirmation expires in {data.expires_in_minutes} minutes.</p>}
      {isPreview && data.confirmation_id && <button className="result-action" type="button" onClick={() => onChoose("Confirm order " + data.confirmation_id)}>Prepare confirmation</button>}
      {tail && <p className="result-tail">{tail}</p>}
    </div>
  );
}

function GenieResponse({ content, onChoose }) {
  const parsed = parseToolResponse(content);
  if (!parsed) {
    // Some older MCP errors are Python dict strings, not JSON.
    const budgetError = typeof content === "string" && content.match(/^\{\s*['"]allowed['"]\s*:\s*False,\s*['"]message['"]\s*:\s*['"]Order exceeds your budget['"],\s*['"]budget['"]\s*:\s*(\d+(?:\.\d+)?),\s*['"]total['"]\s*:\s*(\d+(?:\.\d+)?)\s*\}$/);
    return budgetError ? <div className="result-view"><h3>Order exceeds your budget</h3><p>Your budget is {money(budgetError[1])}. The requested total is {money(budgetError[2])}. Try a different quantity or item.</p></div> : <span>{typeof content === "string" ? content : JSON.stringify(content)}</span>;
  }
  const { data, tail } = parsed;
  if (Array.isArray(data.recommendations) || Array.isArray(data.menu)) {
    return <><DishResults data={data} onChoose={onChoose}/>{tail && <p className="result-tail">{tail}</p>}</>;
  }
  if (Array.isArray(data.restaurants)) {
    return <div className="result-view"><h3>{data.restaurants.length} matching restaurants</h3>
      <div className="dish-results">{data.restaurants.map((r, i) => <article className="dish-result" key={r.id ?? i}>
        <div className="dish-top"><div><strong>{r.name}</strong><small>{r.cuisine} · {r.city}</small></div>{r.rating != null && <span className="dish-rating">★ {r.rating}/5</span>}</div>
        <div className="dish-bottom"><small>{r.is_open === true ? "Open · " : r.is_open === false ? "Closed · " : ""}{r.id}</small>
          {r.id && <button type="button" onClick={() => onChoose("Show menu of " + r.name + " (" + r.id + ")")}>View menu →</button>}</div>
      </article>)}</div>{tail && <p>{tail}</p>}</div>;
  }
  if (data.allowed === false) {
    return <div className="result-view"><h3>{data.message || "This item could not be added"}</h3>
      {data.budget != null && <p>Budget: {money(data.budget)}</p>}{data.total != null && <p>Requested total: {money(data.total)}</p>}
      {tail && <p>{tail}</p>}</div>;
  }
  if (Array.isArray(data.items) || data.order_id || data.confirmation_id) return <OrderResult data={data} tail={tail} onChoose={onChoose}/>;
  if (data.message && (data.dish || data.cart_total != null)) {
    return <div className="result-view"><h3>{data.message}</h3>{data.dish && <p>{data.dish} × {data.quantity ?? 1}</p>}
      {data.cart_total != null && <div className="result-line result-total"><span>Cart total</span><strong>{money(data.cart_total)}</strong></div>}
      {data.remaining_budget != null && <p>Remaining budget: {money(data.remaining_budget)}</p>}{tail && <p>{tail}</p>}</div>;
  }
  // Unknown tool response: preserve every field in a readable fallback.
  return <div className="result-view">{typeof data.message === "string" && <h3>{data.message}</h3>}
    <dl className="result-fallback">{Object.entries(data).filter(([k]) => k !== "message").map(([key, value]) =>
      <div key={key}><dt>{readable(key)}</dt><dd>{value == null ? "Not available" : typeof value === "object" ? JSON.stringify(value, null, 2) : readable(value)}</dd></div>)}</dl>
    {tail && <p>{tail}</p>}</div>;
}


async function readEvents(response, onEvent) {
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || "Request failed (" + response.status + ")");
  }
  if (!response.body) throw new Error("Streaming response unavailable");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const processBlock = (block) => {
    const line = block.split("\n").filter(x=>x.startsWith("data:")).map(x=>x.slice(5).trim()).join("\n");
    if (line) onEvent(JSON.parse(line));
  };
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value,{stream:true});
      buffer = buffer.replaceAll("\r\n","\n");
      let end;
      while ((end=buffer.indexOf("\n\n")) !== -1) {
        const block=buffer.slice(0,end);
        buffer=buffer.slice(end+2);
        processBlock(block);
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) processBlock(buffer);
  } catch (error) {
    await reader.cancel().catch(()=>{});
    throw error;
  } finally { reader.releaseLock(); }
}

function speechText(content) {
  const parsed = parseToolResponse(content);
  if (!parsed) return String(content);
  const data=parsed.data;
  const options=data.recommendations ?? data.menu;
  if (Array.isArray(options)) {
    return "I found " + options.length + " dishes. " + options.slice(0,5).map(d=>
      d.name + ", " + (d.restaurant || data.restaurant || "") + ", " + d.price + " rupees" +
      (d.allergens?.length ? ", listed allergens: " + d.allergens.join(", ") : "")).join(". ");
  }
  if (Array.isArray(data.items)) return (data.message || "Your cart or order") + ". " +
    data.items.map(x=> x.quantity+" "+(x.name||x.dish_id)).join(", ") + (data.total != null ? ". Total "+data.total+" rupees" : "");
  return [data.message,data.status && "Status "+readable(data.status),data.total != null && "Total "+data.total+" rupees",
          data.confirmation_id && "Confirmation ID "+data.confirmation_id].filter(Boolean).join(". ") || "Please review the details on screen.";
}

const STAGES=["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"];
function DeliveryCard({order,onClose}) {
  return <section className="live-tracking">
    <div className="live-heading"><div><h3>Delivery tracking</h3><small>Demo simulator · {order.restaurant || "Your order"}</small></div><button type="button" onClick={onClose}>Close</button></div>
    <p><strong>{readable(order.status)}</strong>{order.estimated_remaining_minutes != null && " · Est. "+order.estimated_remaining_minutes+" min"}</p>
    {STAGES.includes(order.status) && <div className="delivery-progress">{STAGES.map((stage,index)=><div key={stage} className={index<=STAGES.indexOf(order.status)?"achieved":""}><span>{index<=STAGES.indexOf(order.status)?"✓":index+1}</span><small>{readable(stage)}</small></div>)}</div>}
    <small>Order ID: {order.order_id}</small>
  </section>;
}

function App() {
  const [email, setEmail] = useState("");
  const [signupMode,setSignupMode] = useState(false);
  const [signupProfile,setSignupProfile] = useState({name:"",city:"Bengaluru",diet:"veg",allergens:"",budget:"500",address:""});
  const [password, setPassword] = useState("");
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [profile, setProfile] = useState(null);
  const [chatInput, setChatInput] = useState("");
  const [messages, setMessages] = useState([]);
  const [sending, setSending] = useState(false);
  const [showOrderHistory, setShowOrderHistory] = useState(false);
  const [orders, setOrders] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [expandedOrderId, setExpandedOrderId] = useState(null);
  const [cart, setCart] = useState(null);
  const [cartError,setCartError] = useState("");
  const [streamText,setStreamText] = useState("");
  const [trace,setTrace] = useState([]);
  const [listening,setListening] = useState(false);
  const [voiceLang,setVoiceLang] = useState("en-IN");
  const [voiceError,setVoiceError] = useState("");
  const [trackedId,setTrackedId] = useState("");
  const [trackedOrder,setTrackedOrder] = useState(null);
  const [trackingError,setTrackingError] = useState("");
  const messagesRef = useRef(null);
  const recognitionRef = useRef(null);
  const requestRef = useRef(null);
  const activeTokenRef = useRef("");

  const refreshCart = async (authToken=token) => {
    if (!authToken) return;
    try {
      const response=await fetch(API+"/api/cart/",{headers:{Authorization:"Bearer "+authToken}});
      if (!response.ok) throw new Error("Could not load cart");
      const data=await response.json();
      if(activeTokenRef.current===authToken){setCart(data);setCartError("");}
    } catch (err) { if(activeTokenRef.current===authToken)setCartError(err.message); }
  };

  useEffect(()=>{ if(token) refreshCart(token); },[token]);
  useEffect(()=>{ if(messagesRef.current) messagesRef.current.scrollTop=messagesRef.current.scrollHeight; },[messages,sending,streamText,trace]);
  useEffect(()=>{
    if (!token || !trackedId) return;
    const controller=new AbortController();
    setTrackingError("");
    fetch(API+"/api/orders/stream/"+encodeURIComponent(trackedId),{headers:{Authorization:"Bearer "+token},signal:controller.signal})
      .then(response=>readEvents(response,data=>{if(!controller.signal.aborted && activeTokenRef.current===token)setTrackedOrder(data);} ))
      .catch(err=>{if(err.name!=="AbortError") setTrackingError("Live tracking disconnected. Track the order again to reconnect.");});
    return ()=>controller.abort();
  },[token,trackedId]);
  useEffect(()=>()=>{recognitionRef.current?.abort(); requestRef.current?.abort(); window.speechSynthesis?.cancel();},[]);

  const listen = () => {
    const Recognition=window.SpeechRecognition || window.webkitSpeechRecognition;
    if(!Recognition){setVoiceError("Speech input is unavailable in this browser. Try a supported browser or type your message."); return;}
    if(listening){recognitionRef.current?.stop(); return;}
    setVoiceError("");
    const recognition=new Recognition();
    recognitionRef.current=recognition;
    recognition.lang=voiceLang;
    recognition.interimResults=false;
    recognition.continuous=false;
    recognition.onstart=()=>setListening(true);
    recognition.onresult=e=>setChatInput(e.results[0][0].transcript);
    recognition.onerror=e=>setVoiceError("Microphone: "+e.error+". You can still type your request.");
    recognition.onend=()=>setListening(false);
    try {recognition.start();} catch(err){setVoiceError(err.message);}
  };
  const speak = (content) => {
    if(!window.speechSynthesis){setVoiceError("Speech output is not available.");return;}
    window.speechSynthesis.cancel();
    const text=speechText(content);
    const utterance=new SpeechSynthesisUtterance(text);
    utterance.lang=voiceLang;
    window.speechSynthesis.speak(utterance);
  };

  const login = async () => {
    setError("");
    if (!email.trim() || !password) {
      setError("Please enter your email and password.");
      return;
    }
    if(signupMode && (!signupProfile.name.trim() || password.length<8 || signupProfile.budget.trim()==="" || !Number.isInteger(Number(signupProfile.budget)) || Number(signupProfile.budget)<0)){
      setError("Enter a name, password of at least 8 characters, and a valid budget.");return;
    }
    setLoading(true);
    try {
      const response = await fetch(API+(signupMode?"/api/auth/signup":"/api/auth/login"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(signupMode?{email,password,...signupProfile,budget:Number(signupProfile.budget),allergens:signupProfile.allergens.split(",").map(v=>v.trim()).filter(Boolean)}:{email,password}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Login failed");
      const userToken = data.token;
      const profileResponse = await fetch(`${API}/api/auth/profile`, {
        headers: { Authorization: `Bearer ${userToken}` },
      });
      if (!profileResponse.ok) throw new Error("Could not load your profile.");
      const userProfile = await profileResponse.json();
      activeTokenRef.current=userToken;
      setToken(userToken);
      setProfile(userProfile);
      setPassword("");
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const loadOrderHistory = async () => {
    if (!token) return;
    setHistoryLoading(true);
    setHistoryError("");
    try {
      const response = await fetch(`${API}/api/orders/history?limit=20&offset=0`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(typeof data.detail === "string" ? data.detail : "Could not load order history.");
      }
      if(activeTokenRef.current!==token)return;
      setOrders(Array.isArray(data.orders) ? data.orders : []);
      setShowOrderHistory(true);
    } catch (err) {
      if(activeTokenRef.current===token){setHistoryError(err.message);setShowOrderHistory(true);}
    } finally {
      if(activeTokenRef.current===token)setHistoryLoading(false);
    }
  };

  const sendMessage = async () => {
    const message = chatInput.trim();
    if (!message || sending) return;
    const conversationHistory = messages.slice(-8).map(item=>({
      role:item.role==="genie"?"assistant":"user",
      content:typeof item.content==="string"?item.content:JSON.stringify(item.content),
    }));
    setMessages(prev=>[...prev,{role:"user",content:message}]);
    setChatInput("");
    setSending(true);
    setTrace([]);
    setStreamText("");
    const controller=new AbortController();
    requestRef.current=controller;
    let finalReceived=false;
    try {
      const response=await fetch(API+"/api/chat/stream",{
        method:"POST",headers:{"Content-Type":"application/json",Authorization:"Bearer "+token},
        body:JSON.stringify({message,history:conversationHistory}),signal:controller.signal
      });
      await readEvents(response,event=>{
        if(activeTokenRef.current!==token)return;
        if(event.type==="delta") setStreamText(prev=>prev+event.text);
        if(event.type==="tool") setTrace(prev=>[...prev,event]);
        if(event.type==="error") throw new Error(event.message);
        if(event.type==="final"){
          finalReceived=true;
          const content=event.message || "Genie returned an empty response.";
          setMessages(prev=>[...prev,{role:"genie",content,trace:event.trace||[]}]);
          setStreamText("");
          const data=parseToolResponse(content)?.data;
          if(data?.order_id && STAGES.includes(data.status)){
            setTrackedOrder(data); setTrackedId(data.order_id);
          }
          if(data?.status==="CANCELLED" && data.order_id===trackedId){
            setTrackedOrder(data);setTrackedId("");
          }
        }
      });
      if(!finalReceived) throw new Error("Connection ended before a final answer. Check your cart or order status before retrying.");
    } catch(err){
      if(err.name!=="AbortError" && activeTokenRef.current===token) setMessages(prev=>[...prev,{role:"genie",content:"Error: "+err.message}]);
    } finally {
      if(activeTokenRef.current===token){setSending(false);setStreamText("");setTrace([]);refreshCart();requestRef.current=null;}
    }
  };

  const formatDate = (value) => {
    if (!value) return "Date unavailable";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
  };

  const formatStatus = (status) => (status || "UNKNOWN").replaceAll("_", " ");

  if (!token) {
    return (
      <div className="login-page">
        <div className="login-card">
          <div className="login-logo">🍽️</div>
          <h1>Twiggy Genie</h1>
          <p>Your AI-powered food ordering assistant</p>
          {signupMode && <><label>Name</label><input value={signupProfile.name} onChange={e=>setSignupProfile(v=>({...v,name:e.target.value}))} placeholder="Your name"/></>}
          <label>Email address</label>
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder={signupMode?"Enter your email":"Enter your registered email"} />
          <label>Password</label>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Enter your password" onKeyDown={(e) => e.key === "Enter" && login()} />
          {signupMode && <>
            <label>City</label><select value={signupProfile.city} onChange={e=>setSignupProfile(v=>({...v,city:e.target.value}))}>{["Bengaluru","Mumbai","Delhi","Hyderabad","Chennai","Pune"].map(city=><option key={city}>{city}</option>)}</select>
            <label>Diet preference</label><select value={signupProfile.diet} onChange={e=>setSignupProfile(v=>({...v,diet:e.target.value}))}>{["veg","jain","eggetarian","nonveg"].map(diet=><option key={diet}>{diet}</option>)}</select>
            <label>Allergens (comma-separated, optional)</label><input value={signupProfile.allergens} onChange={e=>setSignupProfile(v=>({...v,allergens:e.target.value}))} placeholder="e.g. peanut, dairy"/>
            <label>Default spending budget in ₹</label><input type="number" min="0" value={signupProfile.budget} onChange={e=>setSignupProfile(v=>({...v,budget:e.target.value}))}/>
            <label>Delivery address (optional)</label><input value={signupProfile.address} onChange={e=>setSignupProfile(v=>({...v,address:e.target.value}))} placeholder="Address or latitude, longitude"/>
          </>}
          {error && <div className="login-error">{error}</div>}
          <button className="login-button" onClick={login} disabled={loading}>{loading ? "Please wait..." : signupMode?"Create account":"Login"}</button>
          <button type="button" className="signup-switch" onClick={()=>{setSignupMode(v=>!v);setError("");}}>{signupMode?"Already registered? Log in":"New customer? Create account"}</button>
          <small>Secure authentication powered by JWT</small>
        </div>
      </div>
    );
  }

  return (
    <div className="app">
      <header className="header">
        <div className="brand">🍽️ Twiggy Genie</div>
        <span className="online">● Welcome, {profile?.name}</span>
      </header>
      <main className="dashboard">
        <section className="chat-panel">
          <div className="dashboard-actions">
            <div>
              <h2>🍽️ Twiggy Genie Assistant</h2>
              <p>Welcome, {profile?.name}!</p>
            </div>
            <button className="history-button" onClick={loadOrderHistory} disabled={historyLoading}>
              {historyLoading ? "Loading..." : "📦 Order History"}
            </button>
          </div>

          {showOrderHistory && (
            <section className="order-history">
              <div className="history-heading">
                <div><h3>Your Order History</h3><p>Orders placed using your account.</p></div>
                <button className="close-history" onClick={() => setShowOrderHistory(false)}>Close</button>
              </div>
              {historyError && (
                <div className="history-error">
                  {historyError}
                  <p>Check that the <code>/api/orders/history</code> endpoint is added to your backend and FastAPI has been restarted.</p>
                </div>
              )}
              {!historyError && historyLoading && <p>Loading your orders...</p>}
              {!historyError && !historyLoading && orders.length === 0 && <p className="empty-history">No orders found for this account yet.</p>}
              {!historyError && orders.map((order) => (
                <article className="order-card" key={order.order_id}>
                  <div className="order-card-top">
                    <div>
                      <strong>Order {order.order_id}</strong>
                      <small>{formatDate(order.created_at)}</small>
                    </div>
                    <span className={`order-status ${String(order.status || "").toLowerCase()}`}>{formatStatus(order.status)}</span>
                  </div>
                  <button
                    className="view-order-details"
                    onClick={() => setExpandedOrderId(
                      expandedOrderId === order.order_id ? null : order.order_id
                    )}
                  >
                    {expandedOrderId === order.order_id ? "Hide details" : "View details"}
                  </button>
                  {expandedOrderId === order.order_id && (
                    <div className="order-detail-panel">
                      <p><strong>Order ID:</strong> {order.order_id}</p>
                      <p><strong>Confirmation:</strong> {order.confirmation_id || "Not available"}</p>
                      <p><strong>Placed:</strong> {formatDate(order.created_at)}</p>
                      <h4>Items</h4>
                      <ul className="order-items">
                        {(Array.isArray(order.items) ? order.items : []).map((item, index) => (
                          <li key={`${item.dish_id || item.name}-${index}`}>
                            <span>{item.name || item.dish_id} × {item.quantity || 1}</span>
                            <span>₹{Number(item.unit_price ?? item.price ?? 0) * Number(item.quantity || 1)}</span>
                          </li>
                        ))}
                      </ul>
                      <div className="order-total"><span>Order total</span><strong>₹{order.total ?? 0}</strong></div>
                    </div>
                  )}
                </article>
              ))}
            </section>
          )}

          <section className="live-cart">
            <div className="live-heading"><div><h3>Your cart</h3><small>Updates after each chat request</small></div><button onClick={()=>refreshCart()}>Refresh</button></div>
            {cartError && <p>{cartError}</p>}
            {cart && <>{cart.items?.length ? <div className="result-lines">{cart.items.map(item=><div className="result-line" key={item.dish_id}><span>{item.name} × {item.quantity}</span><strong>{money(item.subtotal)}</strong></div>)}</div> : <p>Your cart is empty.</p>}
              <div className="result-line result-total"><span>Total</span><strong>{money(cart.total)}</strong></div>
              <small>Remaining budget: {money(cart.remaining_budget)}</small>
            </>}
          </section>
          {trackedOrder && <DeliveryCard order={trackedOrder} onClose={()=>{setTrackedId("");setTrackedOrder(null);}} />}
          {trackingError && <p>{trackingError}</p>}
          <div className="messages" ref={messagesRef} aria-live="polite">
            <div className="genie-message">Hello! What would you like to eat today?</div>
            {messages.map((msg, index) => (
              <div key={index} className={msg.role === "user" ? "user-message" : "genie-message"}>{msg.role === "user" ? msg.content : <>
                {msg.trace?.length>0 && <details className="tool-trace"><summary>Tool calls ({msg.trace.length})</summary>{msg.trace.map((step,i)=><div key={i}>{readable(step.tool)} · {step.status}</div>)}</details>}
                <GenieResponse content={msg.content} onChoose={setChatInput}/>
                <button className="speak-button" type="button" onClick={()=>speak(msg.content)}>🔊 Read aloud</button>
              </>}</div>
            ))}
            {sending && <div className="genie-message">
              {trace.map((step,index)=><div className="tool-event" key={index}>{readable(step.tool)} · {step.status}</div>)}
              {streamText && !/tool_call|call:|<\|/.test(streamText) ? streamText : "Genie is working…"}
            </div>}
          </div>
          <div className="voice-controls">
            <label htmlFor="voiceLang">Voice language</label>
            <select id="voiceLang" value={voiceLang} onChange={e=>setVoiceLang(e.target.value)}>
              <option value="en-IN">English (India)</option><option value="hi-IN">Hindi / Hinglish</option>
            </select>
            <button type="button" className={listening?"mic listening":"mic"} aria-pressed={listening} onClick={listen} disabled={sending}>{listening?"■ Stop microphone":"🎙 Speak"}</button>
            {voiceError && <span role="status">{voiceError}</span>}
          </div>
          <div className="chat-input">
            <input value={chatInput} onChange={(e) => setChatInput(e.target.value)} onKeyDown={(e) => e.key === "Enter" && sendMessage()} placeholder="Find restaurants in Bengaluru..." />
            <button onClick={sendMessage} disabled={sending}>Send ↑</button>
          </div>
          <p>City: {profile?.city}</p>
          <p>Diet: {profile?.diet}</p>
          <p>Budget: ₹{profile?.budget}</p>
          <p>Allergens: {profile?.allergens?.join(", ") || "None"}</p>
          <button onClick={() => {
            activeTokenRef.current="";
            setSending(false);
            setHistoryLoading(false);
            setStreamText("");
            requestRef.current?.abort();
            recognitionRef.current?.abort();
            window.speechSynthesis?.cancel();
            setTrackedId("");
            setTrackedOrder(null);
            setCart(null);
            setCartError("");
            setTrace([]);
            setToken("");
            setProfile(null);
            setMessages([]);
            setChatInput("");
            setOrders([]);
            setShowOrderHistory(false);
            setEmail("");
          }}>Logout</button>
        </section>
      </main>
    </div>
  );
}

export default App;
