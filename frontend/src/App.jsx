import { useCallback, useEffect, useState } from 'react';
import { useChat } from './hooks/useChat';
import {
  adjustCartItem,
  checkHealth,
  checkoutCart,
  clearCart,
  getCart,
  getMe,
  getMenu,
  logout,
} from './lib/api';
import Header from './components/Header';
import QuickPrompts from './components/QuickPrompts';
import ChatWindow from './components/ChatWindow';
import InputBar from './components/InputBar';
import LoginScreen from './components/LoginScreen';
import CartPanel from './components/CartPanel';

const EMPTY_CART = {
  items: [],
  total: 0,
  amount_in_cents: 0,
  min_amount_in_cents: 150000,
  can_checkout: false,
};

export default function App() {
  const [user, setUser] = useState(null);
  const [checkingAuth, setCheckingAuth] = useState(true);

  useEffect(() => {
    getMe()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setCheckingAuth(false));
  }, []);

  if (checkingAuth) {
    return (
      <div className="text-sm text-[#6b7280] animate-pulse">Verificando sesión…</div>
    );
  }

  if (!user) {
    return <LoginScreen onAuthenticated={setUser} />;
  }

  return <ChatApp key={user.username} user={user} onLogout={() => setUser(null)} />;
}

function ChatApp({ user, onLogout }) {
  const [health, setHealth] = useState(null);
  const [cartOpen, setCartOpen] = useState(false);
  const [menu, setMenu] = useState([]);
  const [cart, setCart] = useState(EMPTY_CART);
  const [busy, setBusy] = useState(false);
  const [cartError, setCartError] = useState('');
  const [checkout, setCheckout] = useState(null);

  const {
    messages,
    isStreaming,
    isTyping,
    threadId,
    setIsStreaming,
    sendMessage,
    resetConversation,
  } = useChat({ username: user.username, onUnauthorized: onLogout });

  useEffect(() => {
    checkHealth()
      .then(setHealth)
      .catch(() => setHealth(null));
    getCart(threadId)
      .then(setCart)
      .catch(() => setCart(EMPTY_CART));
  }, [threadId]);

  useEffect(() => {
    if (!cartOpen) return;
    getMenu()
      .then(data => setMenu(data.items || []))
      .catch(err => setCartError(err.message || 'No se pudo cargar el menú'));
  }, [cartOpen]);

  function handleApiError(err) {
    if (err.status === 401) {
      onLogout();
      return;
    }
    setCartError(err.message || 'Error al actualizar el carrito');
  }

  const handleAdjust = useCallback(async (itemId, delta) => {
    setBusy(true);
    setCartError('');
    try {
      setCart(await adjustCartItem(threadId, itemId, delta));
      setCheckout(null);
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusy(false);
    }
  }, [threadId, onLogout]);

  const handleClear = useCallback(async () => {
    setBusy(true);
    setCartError('');
    try {
      setCart(await clearCart(threadId));
      setCheckout(null);
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusy(false);
    }
  }, [threadId, onLogout]);

  const handleCheckout = useCallback(async () => {
    setBusy(true);
    setCartError('');
    try {
      setCheckout(await checkoutCart(threadId));
    } catch (err) {
      handleApiError(err);
    } finally {
      setBusy(false);
    }
  }, [threadId, onLogout]);

  function handleReset() {
    if (window.confirm('¿Deseas iniciar una nueva conversación y reiniciar el historial?')) {
      resetConversation();
      setCart(EMPTY_CART);
      setCheckout(null);
    }
  }

  async function handleLogout() {
    try {
      await logout();
    } catch {
      // Cerramos la sesión local aunque la petición falle
    }
    onLogout();
  }

  const cartCount = (cart.items || []).reduce((sum, row) => sum + row.quantity, 0);

  return (
    <>
      <div className="w-full max-w-3xl bg-white rounded-2xl shadow-card flex flex-col h-[94vh] overflow-hidden border border-[#ece7e0]">
        <Header
          health={health}
          user={user}
          cartCount={cartCount}
          onOpenCart={() => setCartOpen(true)}
          onReset={handleReset}
          onLogout={handleLogout}
        />

        <QuickPrompts
          onSelect={sendMessage}
          onOpenCart={() => setCartOpen(true)}
          disabled={isTyping}
        />

        <ChatWindow
          messages={messages}
          isTyping={isTyping}
          onAction={sendMessage}
          onOpenCart={() => setCartOpen(true)}
          disabled={isTyping}
        />

        <InputBar
          isStreaming={isStreaming}
          isBusy={isTyping}
          threadId={threadId}
          onStreamingChange={setIsStreaming}
          onSend={sendMessage}
        />
      </div>

      <CartPanel
        open={cartOpen}
        onClose={() => setCartOpen(false)}
        menu={menu}
        cart={cart}
        busy={busy}
        error={cartError}
        checkout={checkout}
        onAdjust={handleAdjust}
        onClear={handleClear}
        onCheckout={handleCheckout}
      />
    </>
  );
}
