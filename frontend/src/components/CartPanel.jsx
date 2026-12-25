import { useState } from 'react';

const money = new Intl.NumberFormat('es-CO', {
  style: 'currency',
  currency: 'COP',
  maximumFractionDigits: 0,
});

const TIPO_LABEL = { comida: '🍽️ Comida', bebida: '🥤 Bebidas', postre: '🍰 Postres' };

export default function CartPanel({
  open,
  onClose,
  menu,
  cart,
  busy,
  error,
  checkout,
  onAdjust,
  onClear,
  onCheckout,
}) {
  const [pendingId, setPendingId] = useState(null);

  if (!open) return null;

  async function handleAdjust(itemId, delta) {
    setPendingId(itemId);
    try {
      await onAdjust(itemId, delta);
    } finally {
      setPendingId(null);
    }
  }

  const quantities = new Map((cart?.items || []).map(row => [row.item_id, row.quantity]));
  const groups = ['comida', 'bebida', 'postre'];

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-[#1a1a2e]/40 backdrop-blur-[2px]" onClick={onClose}>
      <aside
        className="w-full max-w-md h-full bg-[#fdfaf6] shadow-2xl flex flex-col animate-fade-up"
        onClick={e => e.stopPropagation()}
        aria-label="Carrito y menú"
      >
        <div className="bg-gradient-to-r from-emerald-700 to-teal-600 px-5 py-4 text-white flex items-start justify-between gap-3">
          <div>
            <h2 className="font-display font-bold text-lg tracking-tight">🛒 Arma tu pedido</h2>
            <p className="text-[11px] text-emerald-100 mt-0.5">
              Suma o resta con botones · el servidor calcula el total
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Cerrar carrito"
            className="rounded-lg bg-white/15 hover:bg-white/25 px-2.5 py-1 text-sm font-semibold transition"
          >
            ✕
          </button>
        </div>

        <div className="flex-1 overflow-y-auto chat-scroll px-4 py-4 space-y-5">
          {error && (
            <p role="alert" className="rounded-lg bg-red-50 border border-red-200 px-3 py-2 text-xs text-red-700">
              {error}
            </p>
          )}

          {checkout?.payment_url && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5 text-xs text-emerald-900">
              <p className="font-semibold mb-1">
                💳 Pedido {checkout.order_id} · {money.format(checkout.total)} COP
              </p>
              <a
                href={checkout.payment_url}
                target="_blank"
                rel="noopener noreferrer"
                className="font-medium text-emerald-800 underline break-all"
              >
                {checkout.payment_url}
              </a>
              <p className="mt-1.5 text-[11px] text-emerald-700">
                El carrito se vacía cuando Wompi confirma el pago.
              </p>
            </div>
          )}

          <section>
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-xs font-bold uppercase tracking-wider text-[#6b7280]">
                En tu carrito
              </h3>
              <button
                type="button"
                onClick={onClear}
                disabled={busy || !cart?.items?.length}
                className="text-[11px] text-[#9ca3af] hover:text-red-600 disabled:opacity-40"
              >
                🗑️ Vaciar
              </button>
            </div>

            {(cart?.items || []).length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#e5e0d8] bg-white/60 px-4 py-6 text-center text-xs text-[#6b7280]">
                Aún no hay productos. Elige del menú de abajo con el botón <strong>+</strong>.
              </div>
            ) : (
              <ul className="space-y-2">
                {cart.items.map(row => (
                  <li
                    key={row.item_id}
                    className="flex items-center justify-between gap-2 rounded-xl border border-[#ece7e0] bg-white px-3 py-2.5"
                  >
                    <div className="min-w-0">
                      <p className="text-sm font-semibold text-[#1a1a2e] truncate">{row.name}</p>
                      <p className="text-[11px] text-[#6b7280]">
                        {money.format(row.unit_price)} c/u · {money.format(row.subtotal)}
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        aria-label={`Quitar una unidad de ${row.name}`}
                        disabled={busy || pendingId === row.item_id}
                        onClick={() => handleAdjust(row.item_id, -1)}
                        className="w-8 h-8 rounded-lg bg-[#f0ece5] hover:bg-[#e5ded3] text-[#1a1a2e] font-bold text-sm transition disabled:opacity-50"
                      >
                        −
                      </button>
                      <span className="w-6 text-center text-sm font-semibold tabular-nums">
                        {row.quantity}
                      </span>
                      <button
                        type="button"
                        aria-label={`Sumar una unidad de ${row.name}`}
                        disabled={busy || pendingId === row.item_id}
                        onClick={() => handleAdjust(row.item_id, 1)}
                        className="w-8 h-8 rounded-lg bg-emerald-100 hover:bg-emerald-200 text-emerald-800 font-bold text-sm transition disabled:opacity-50"
                      >
                        +
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h3 className="text-xs font-bold uppercase tracking-wider text-[#6b7280] mb-2">
              Menú oficial
            </h3>
            {groups.map(tipo => {
              const items = (menu || []).filter(item => item.tipo === tipo);
              if (!items.length) return null;
              return (
                <div key={tipo} className="mb-4">
                  <p className="text-[11px] font-semibold text-[#9ca3af] mb-1.5">{TIPO_LABEL[tipo] || tipo}</p>
                  <ul className="space-y-1.5">
                    {items.map(item => {
                      const qty = quantities.get(item.item_id) || 0;
                      return (
                        <li
                          key={item.item_id}
                          className="flex items-center justify-between gap-2 rounded-xl border border-[#ece7e0] bg-white px-3 py-2"
                        >
                          <div className="min-w-0">
                            <p className="text-xs font-semibold text-[#1a1a2e] truncate">{item.name}</p>
                            <p className="text-[11px] text-emerald-700 font-medium">
                              {money.format(item.unit_price)}
                              {qty > 0 && <span className="ml-2 text-[#6b7280]">· {qty} en carrito</span>}
                            </p>
                          </div>
                          <button
                            type="button"
                            aria-label={`Agregar ${item.name}`}
                            disabled={busy || pendingId === item.item_id}
                            onClick={() => handleAdjust(item.item_id, 1)}
                            className="shrink-0 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold px-3 py-1.5 transition disabled:opacity-50"
                          >
                            + Agregar
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              );
            })}
          </section>
        </div>

        <div className="border-t border-[#ece7e0] bg-white px-4 py-3.5 space-y-2">
          <div className="flex items-baseline justify-between">
            <span className="text-xs font-semibold text-[#6b7280]">Total calculado por el backend</span>
            <span className="font-display text-xl font-bold text-emerald-800">
              {money.format(cart?.total || 0)} <span className="text-xs font-medium">COP</span>
            </span>
          </div>
          {cart && !cart.can_checkout && cart.amount_in_cents > 0 && (
            <p className="text-[11px] text-amber-700">
              ⚠️ Wompi requiere mínimo {money.format(cart.min_amount_in_cents / 100)} COP.
            </p>
          )}
          <button
            type="button"
            onClick={onCheckout}
            disabled={busy || !cart?.can_checkout}
            className="w-full rounded-xl bg-gradient-to-r from-emerald-600 to-teal-600 px-4 py-3 text-sm font-semibold text-white shadow-sm transition hover:from-emerald-700 hover:to-teal-700 active:translate-y-0 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {busy ? 'Procesando…' : '💳 Pagar total con Wompi'}
          </button>
          <p className="text-center text-[10px] text-[#9ca3af]">
            La IA no calcula ni modifica precios, cantidades ni totales.
          </p>
        </div>
      </aside>
    </div>
  );
}
