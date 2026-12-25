const EMOJIS = {
  search_catalog: '🔍',
  filter_products: '🔍',
  get_product_details: '📦',
  add_to_cart: '🛒',
  view_cart: '🛒',
  remove_from_cart: '🗑️',
  update_cart_quantity: '🔢',
  place_order: '🛍️',
  pay_cart_total: '💳',
  pay_with_wompi: '💳',
  get_order_status: '📦',
  search_knowledge: '📚',
};

function getToolEmoji(name) {
  return EMOJIS[name] || '🛠️';
}

const CART_TOOLS = new Set([
  'view_cart', 'add_to_cart', 'remove_from_cart', 'update_cart_quantity',
]);

function hasTool(message, name) {
  return (message.tools || []).some(t => t.name === name);
}

function getContextActions(message) {
  const used = (message.tools || []).map(t => t.name);
  const hasCart = used.some(name => CART_TOOLS.has(name));
  const hasPayment = hasTool(message, 'pay_cart_total')
    || hasTool(message, 'place_order')
    || hasTool(message, 'pay_with_wompi')
    || /checkout\.wompi\.co\/l\//.test(message.content || '');

  if (hasPayment) {
    return [
      { label: '🛒 Sumar / quitar productos', openCart: true },
      { label: '📦 Estado del pedido', prompt: '¿Cuál es el estado de mi pedido?' },
    ];
  }
  if (hasCart) {
    return [
      { label: '➕ Sumar / restar productos', openCart: true },
      { label: '💳 Pagar total', prompt: 'pagar total' },
    ];
  }
  if (hasTool(message, 'search_catalog')) {
    return [
      { label: '🛒 Armar pedido con botones', openCart: true },
      { label: '💳 Pagar total', prompt: 'pagar total' },
    ];
  }
  return [];
}

function renderWithLinks(text) {
  const parts = String(text || '…').split(/(https?:\/\/[^\s<>]+)/g);
  return parts.map((part, i) => {
    if (!/^https?:\/\//.test(part)) return part;
    // Separa puntuación de cierre que el modelo pueda pegar al final de la URL
    // (ej. "(https://checkout.wompi.co/l/test_vm6GJF)"), para no romper el link.
    const match = part.match(/^(.*?)([)\]}.,;:!?>'"»]+)$/);
    const url = match ? match[1] : part;
    const trailing = match ? match[2] : '';
    return (
      <span key={i}>
        <a
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          className="text-[#b45309] underline font-medium hover:text-[#92400e]"
        >
          {url}
        </a>
        {trailing}
      </span>
    );
  });
}

function BotContent({ message }) {
  if (message.items) {
    return (
      <div>
        <div>{message.content.replace('html:', '')}</div>
        <ul className="list-disc ml-5 mt-1.5 space-y-0.5 text-[#4b5563]">
          {message.items.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ul>
        <br />
        ¿Qué estás buscando hoy?
      </div>
    );
  }

  if (message.content.startsWith('html:')) {
    return (
      <div
        dangerouslySetInnerHTML={{ __html: message.content.slice(5) }}
      />
    );
  }

  return <span>{renderWithLinks(message.content)}</span>;
}

export default function Message({ message, onAction, onOpenCart, disabled }) {
  const isUser = message.role === 'user';

  if (isUser) {
    return (
      <div className="flex justify-end">
        <div className="bubble-user whitespace-pre-wrap shadow-glow-sm">
          {message.content}
        </div>
      </div>
    );
  }

  const actions = getContextActions(message);

  return (
    <div className="flex flex-col items-start gap-1.5 animate-fade-up">
      <div className="bubble-bot shadow-card whitespace-pre-wrap">
        {message.tools && message.tools.length > 0 && (
          <div className="flex flex-wrap gap-1.5 mb-2">
            {message.tools.map((tool, i) => (
              <span key={i} className="tool-badge">
                <span aria-hidden="true">{getToolEmoji(tool.name)}</span>
                <span>
                  {tool.name}
                  {tool.status === 'running' ? '…' : ' ✓'}
                </span>
              </span>
            ))}
          </div>
        )}
        <BotContent message={message} />
        {actions.length > 0 && (onAction || onOpenCart) && (
          <div className="flex flex-wrap gap-1.5 mt-3 pt-2 border-t border-[#f0ece5]">
            {actions.map(action => (
              <button
                key={action.label}
                type="button"
                className="chip chip-sm"
                disabled={disabled}
                onClick={() => {
                  if (action.openCart && onOpenCart) onOpenCart();
                  else if (action.prompt && onAction) onAction(action.prompt);
                }}
              >
                {action.label}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
