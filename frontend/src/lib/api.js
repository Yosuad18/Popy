export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function parseResponse(response) {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.detail || `Error de API (${response.status})`);
  }

  return response.json();
}

function authFetch(path, options = {}) {
  return fetch(path, {
    credentials: 'include',
    ...options,
  });
}

export async function checkHealth() {
  return parseResponse(await authFetch('/health'));
}

export async function getMe() {
  return parseResponse(await authFetch('/api/auth/me'));
}

export async function login(username, password) {
  return parseResponse(await authFetch('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  }));
}

export async function register(username, password) {
  return parseResponse(await authFetch('/api/auth/register', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  }));
}

export async function logout() {
  return parseResponse(await authFetch('/api/auth/logout', { method: 'POST' }));
}

export async function getMenu() {
  return parseResponse(await authFetch('/api/cart/menu'));
}

export async function getCart(threadId) {
  return parseResponse(await authFetch(`/api/cart?thread_id=${encodeURIComponent(threadId)}`));
}

export async function adjustCartItem(threadId, itemId, delta) {
  return parseResponse(await authFetch('/api/cart/items', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ thread_id: threadId, item_id: itemId, delta }),
  }));
}

export async function setCartQuantity(threadId, itemId, quantity) {
  return parseResponse(await authFetch(`/api/cart/items/${itemId}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ thread_id: threadId, quantity }),
  }));
}

export async function clearCart(threadId) {
  return parseResponse(await authFetch(`/api/cart?thread_id=${encodeURIComponent(threadId)}`, {
    method: 'DELETE',
  }));
}

export async function checkoutCart(threadId) {
  return parseResponse(await authFetch('/api/cart/checkout', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ thread_id: threadId }),
  }));
}

export async function sendMessage(message, threadId) {
  return parseResponse(await authFetch('/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, thread_id: threadId }),
  }));
}

export async function streamMessage(message, threadId, onEvent) {
  const response = await authFetch('/chat/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, thread_id: threadId }),
  });

  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.detail || `Error de API (${response.status})`);
  }
  if (!response.body) {
    throw new Error('El navegador no puede leer la respuesta SSE.');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  function dispatchEvents() {
    const events = buffer.split(/\r?\n\r?\n/);
    buffer = events.pop() || '';

    for (const event of events) {
      let eventType = 'message';
      const data = [];

      for (const line of event.split(/\r?\n/)) {
        if (line.startsWith('event:')) eventType = line.slice(6).trim();
        if (line.startsWith('data:')) data.push(line.slice(5).trim());
      }

      if (data.length) onEvent(eventType, JSON.parse(data.join('\n')));
    }
  }

  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      dispatchEvents();
      if (done) break;
    }
  } finally {
    reader.releaseLock();
  }
}
