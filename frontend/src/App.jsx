import { useEffect, useState } from 'react';
import { useChat } from './hooks/useChat';
import { checkHealth, getMe, logout } from './lib/api';
import Header from './components/Header';
import QuickPrompts from './components/QuickPrompts';
import ChatWindow from './components/ChatWindow';
import InputBar from './components/InputBar';
import LoginScreen from './components/LoginScreen';

export default function App() {
  const [user, setUser] = useState(null);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [health, setHealth] = useState(null);

  const {
    messages,
    isStreaming,
    isTyping,
    threadId,
    setIsStreaming,
    sendMessage,
    resetConversation,
  } = useChat({ onUnauthorized: () => setUser(null) });

  useEffect(() => {
    getMe()
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setCheckingAuth(false));
  }, []);

  useEffect(() => {
    if (!user) return;
    checkHealth()
      .then(setHealth)
      .catch(() => setHealth(null));
  }, [user]);

  function handleReset() {
    if (window.confirm('¿Deseas iniciar una nueva conversación y reiniciar el historial?')) {
      resetConversation();
    }
  }

  function handleQuickPrompt(prompt) {
    sendMessage(prompt);
  }

  async function handleLogout() {
    try {
      await logout();
    } catch {
      // Cerramos la sesión local aunque la petición falle
    }
    setUser(null);
    setHealth(null);
  }

  if (checkingAuth) {
    return (
      <div className="text-sm text-[#6b7280] animate-pulse">Verificando sesión…</div>
    );
  }

  if (!user) {
    return <LoginScreen onAuthenticated={setUser} />;
  }

  return (
    <div className="w-full max-w-3xl bg-white rounded-2xl shadow-card flex flex-col h-[94vh] overflow-hidden border border-[#ece7e0]">
      <Header
        health={health}
        user={user}
        onReset={handleReset}
        onLogout={handleLogout}
      />

      <QuickPrompts onSelect={handleQuickPrompt} disabled={isTyping} />

      <ChatWindow
        messages={messages}
        isTyping={isTyping}
        onAction={handleQuickPrompt}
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
  );
}
