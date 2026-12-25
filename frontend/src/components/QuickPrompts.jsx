import TypingIndicator from './TypingIndicator';

const PROMPTS = [
  { label: '🍽️ Ver menú', prompt: '¿Qué tienen en el menú? Muéstrame todos los platos y bebidas con sus precios.' },
  { label: '🛒 Ver carrito', prompt: 'muéstrame mi carrito' },
  { label: '💳 Pagar total', prompt: 'pagar total' },
  { label: '🏷️ Descuentos', prompt: '¿Qué descuentos o promociones tienen vigentes?' },
  { label: '📦 Estado pedido', prompt: '¿Cuál es el estado del pedido ORD-2003?' },
];

export default function QuickPrompts({ onSelect, onOpenCart, disabled }) {
  return (
    <div className="bg-[#fdfaf6] px-4 py-2.5 border-b border-[#ece7e0] flex items-center gap-2 overflow-x-auto chat-scroll">
      <span className="font-display font-semibold text-xs text-[#b0a99b] uppercase tracking-wider shrink-0">
        Prueba rápida
      </span>
      <button
        type="button"
        onClick={onOpenCart}
        className="chip animate-fade-up bg-emerald-50 border-emerald-200 text-emerald-800 font-semibold"
      >
        🛒 Armar pedido
      </button>
      {PROMPTS.map((item, i) => (
        <button
          key={item.label}
          className={`chip animate-fade-up stagger-${i + 1} ${disabled ? 'opacity-50 pointer-events-none' : ''}`}
          onClick={() => onSelect(item.prompt)}
          disabled={disabled}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}