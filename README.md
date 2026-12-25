# 🍽️ Restaurante Chatbot

Un asistente conversacional de **restaurante** construido con **FastAPI**, **LangChain**, **LangGraph** y **Pydantic**. Permite a los usuarios consultar el menú, gestionar reservas, realizar pedidos y obtener respuestas sobre políticas de descuentos y atención al cliente mediante un agente con memoria multi-turno y herramientas invocables.

---

## 📁 Estructura del Proyecto

```
Chatbot/
├── .env                        # Variables de entorno (claves API, ajustes)
├── .env.example                # Plantilla de configuración
├── .gitignore                  # Archivos ignorados por Git
├── README.md                   # Documentación del proyecto
├── requirements.txt            # Dependencias de Python
├── app/
│   ├── __init__.py
│   ├── config.py               # Configuración con Pydantic Settings
│   ├── main.py                 # Servidor FastAPI, CORS y UI interactiva
│   ├── data/                   # Datos e-commerce
│   │   ├── __init__.py
│   │   ├── products.py         # Catálogo de productos simulado (24 productos)
│   │   └── knowledge_base.py   # Base de conocimientos: políticas y preguntas frecuentes
│   ├── agent/                  # Módulo del Agente LangGraph
│   │   ├── __init__.py
│   │   ├── state.py            # Define el estado del grafo (AgentState)
│   │   ├── tools.py            # Herramientas e-commerce que el agente puede invocar
│   │   ├── graph.py            # Definición de nodos y bordes con LangGraph
│   │   └── main.py             # Ejecución del agente y modo interactivo de consola
│   ├── routers/                # Endpoints de la API FastAPI
│   │   ├── __init__.py
│   │   ├── health.py           # GET /health
│   │   └── chat.py             # POST /chat, POST /chat/stream, GET /chat/history/{thread_id}
│   └── schemas/                # Modelos y esquemas de validación Pydantic
│       ├── __init__.py
│       └── chat.py             # ChatRequest, ChatResponse, HealthResponse
└── tests/
    ├── __init__.py
    └── test_api.py             # Suite de pruebas automatizadas con pytest
```

---

## 🛒 Herramientas E-Commerce

El agente dispone de un conjunto de herramientas para gestionar la experiencia de compra completa:

| Herramienta | Descripción |
|---|---|
| `search_catalog` | Busca productos por nombre, descripción o categoría. |
| `filter_products` | Filtra el catálogo por categoría y/o rango de precio. |
| `get_product_details` | Muestra la información completa de un producto por su ID. |
| `add_to_cart` | Añade productos al carrito de la sesión del usuario. |
| `view_cart` | Muestra el contenido actual del carrito y el total. |
| `remove_from_cart` | Elimina un producto del carrito por su ID. |
| `place_order` | Realiza el pedido con los productos del carrito y genera un ID de orden (`ORD-XXXX`). |
| `get_order_status` | Consulta el estado de un pedido existente. |
| `search_knowledge` | RAG sobre la base de conocimientos: envíos, devoluciones, pagos, soporte y promociones. |

### Catálogo de Productos

- **5 categorías**: Electrónica, Ropa, Hogar y Cocina, Deportes y Libros.
- **24 productos** simulados con `id`, `name`, `description`, `category`, `price` y `stock`.
- El carrito y los pedidos se almacenan **en memoria**, keyed por `thread_id` (sesión del usuario).

### Módulos de Datos

- **[app/data/products.py](file:///c:/Users/APRENDIZ%20TARDE/Desktop/Chatbot/app/data/products.py)**: Catálogo de productos y funciones `search_products()` / `get_product_by_id()`.
- **[app/data/knowledge_base.py](file:///c:/Users/APRENDIZ%20TARDE/Desktop/Chatbot/app/data/knowledge_base.py)**: Base de conocimientos con políticas de envío, devoluciones, pagos, pedidos, cuentas, contacto, productos y promociones.

---

## 🌟 Componentes de `app/agent/`

- **[app/agent/state.py](file:///c:/Users/APRENDIZ%20TARDE/Desktop/Chatbot/app/agent/state.py)**: Define `AgentState` con anotación `add_messages` para preservar el historial de la conversación.
- **[app/agent/tools.py](file:///c:/Users/APRENDIZ%20TARDE/Desktop/Chatbot/app/agent/tools.py)**: Define todas las herramientas e-commerce invocables por el agente.
- **[app/agent/graph.py](file:///c:/Users/APRENDIZ%20TARDE/Desktop/Chatbot/app/agent/graph.py)**: Ensambla el `StateGraph` de LangGraph, conecta el nodo del agente con las herramientas vía `ToolNode`, enruta con `should_continue` y compila con el checkpointer `MemorySaver`.
- **[app/agent/main.py](file:///c:/Users/APRENDIZ%20TARDE/Desktop/Chatbot/app/agent/main.py)**: Función `run_agent()` y modo consola interactivo (`python -m app.agent.main`).

---

## 🚀 Guía de Inicio Rápido

### 1. Activar el Entorno Virtual

##crear entorno
python -m venv .venv
**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
```

**Linux / macOS:**
```bash
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2. Configurar Variables de Entorno
Copia `.env.example` a `.env` y configura tu clave de OpenAI:
```env
OPENAI_API_KEY=sk-tu-clave-aqui
OPENAI_MODEL=gpt-4o-mini
OPENAI_TEMPERATURE=0.7
HOST=127.0.0.1
PORT=8000
DEBUG=True
```
*(Nota: Si no configuras la clave de OpenAI inmediatamente, el agente funcionará en **Modo Demostración**, mostrando una vista previa de las herramientas e-commerce).*

### 3. Ejecutar el Agente

#### Opción A: Servidor Web FastAPI
```bash
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
- **Demo Web**: [http://127.0.0.1:8000/demo](http://127.0.0.1:8000/demo)
- **Documentación Swagger**: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

#### Opción B: Modo Consola Interactivo
```bash
python -m app.agent.main
```

---

## 📡 Endpoints de la API

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/` | Estado del servicio y enlaces de navegación |
| `GET` | `/health` | Chequeo de salud y estado de OpenAI |
| `GET` | `/demo` | Interfaz web de chat interactiva en el navegador |
| `POST` | `/chat` | Enviar mensaje con memoria de sesión (`thread_id`) |
| `POST` | `/chat/stream` | Streaming de respuestas en tiempo real (Server-Sent Events) |
| `GET` | `/chat/history/{thread_id}` | Historial completo de mensajes para una sesión |
| `DELETE` | `/chat/history/{thread_id}` | Reiniciar el historial de una sesión |
| `GET` | `/chat/tools` | Listar todas las herramientas registradas del agente |
| `GET` | `/chat/graph` | Diagrama Mermaid del grafo de LangGraph |
| `GET` | `/docs` | Documentación interactiva Swagger UI |

---

## 🧪 Ejecutar Pruebas Automatizadas

```bash
pytest -v
```

---

## 🧩 Ejemplos de Uso

Prueba el asistente desde la UI (`/demo`) o la consola con mensajes como:

- "Muéstrame productos de electrónica"
- "Busca audífonos en el catálogo"
- "¿Cuál es el detalle del producto 3?"
- "Añade el producto 6 al carrito, cantidad 2"
- "Ver mi carrito de compras"
- "Quiero hacer el pedido"
- "¿Cuáles son sus políticas de devolución?"
- "¿Cuánto tarda el envío?"

---

## 💳 Pagos con Wompi (MCP)

El cobro de pedidos se realiza a través del **servidor MCP comunitario** `@codespar/mcp-wompi`
(no oficial de Wompi/Bancolombia), tanto desde el agente LangGraph como desde OpenCode
(configurado globalmente en `~/.config/opencode/opencode.json`).

### Configuración
Añade a `.env` (nunca lo commitees) las llaves de Sandbox o Producción:

```env
WOMPI_PUBLIC_KEY=pub_test_...
WOMPI_PRIVATE_KEY=prv_test_...
WOMPI_EVENTS_SECRET=test_events_...
WOMPI_ENV=sandbox
```

### Flujo (carrito con botones + cálculo 100 % en el backend)
> **Anti prompt injection:** el LLM **no suma, no multiplica y no fija precios**. El catálogo oficial
> (`app/data/restaurant_data.py`) y la aritmética en centavos enteros viven en `app/services/cart.py`.
> El agente solo tiene herramientas de lectura (`CHAT_TOOLS`: `search_catalog`, `view_cart`,
> `pay_cart_total`, `get_order_status`); no puede modificar el carrito ni recibir un `price` del prompt.

1. En la interfaz, **🛒 Arma tu pedido / 🛒 Pedido** abre el panel con el menú oficial:
   botón **+ Agregar** por producto y **− / +** por unidad en el carrito. Cada clic llama a
   `POST /api/cart/items` (`item_id` + `delta`) o `PUT /api/cart/items/{item_id}` (`quantity`),
   validados con `if/elif/else` contra el catálogo y la sesión del usuario.
2. `GET /api/cart` devuelve subtotales y total calculados por el servidor; el panel los muestra
   directamente (la IA nunca escribe ese total).
3. **💳 Pagar total** (`POST /api/cart/checkout`) crea (o reutiliza) el pedido `ORD-...` y el enlace
   Web Checkout vía MCP `create_payment_link` **por el monto exacto en centavos calculado por el
   backend** (mínimo $1.500 COP = `150000` centavos). En el chat, `pagar total` usa la misma función
   `pay_cart_total`.
4. El carrito **no se vacía** al generar el enlace: sigue siendo editable y, si cambia, el siguiente
   «pagar total» genera un nuevo cobro con el total actualizado.
5. Wompi envía `transaction.updated` a `POST /api/payments/webhook`; el endpoint valida la firma
   vía MCP (`validate_webhook_signature`), actualiza el pedido a `Pagado` / `Pago rechazado` y
   **vacía el carrito solo cuando el pago es `APPROVED` y corresponde al carrito vigente**.

En la interfaz hay botones rápidos (`Armar pedido`, `Ver menú`, `Ver carrito`, `Pagar total`,
`Descuentos`, `Estado pedido`) y acciones contextuales que abren el panel del carrito en lugar de
pedirle a la IA que modifique cantidades por texto.

### Webhook con ngrok (Sandbox)
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
ngrok http 8000
```
En `comercios.wompi.co` → Sandbox → *Desarrolladores* → **URL de eventos**, configura:
`https://<id>.ngrok-free.app/api/payments/webhook`.
El inspector de ngrok (`http://127.0.0.1:4040`) muestra los eventos recibidos.

> **Link fijo para demos:** si defines `WOMPI_FIXED_CHECKOUT_URL` en `.env`, todos los pedidos
> devuelven ese mismo enlace en lugar de crear uno nuevo por MCP. Úsalo solo en Sandbox: el
> monto del checkout queda fijo y un link `single_use` deja de servir tras el primer pago.
> Déjalo vacío para cobrar el total real de cada carrito.

---

## 🔐 Autenticación y seguridad (MySQL + bcrypt)

La app usa **MySQL** para usuarios, sesiones, auditoría y límites de intentos; **bcrypt**
(`rounds=12`) para contraseñas y cookies `HttpOnly` + `SameSite=Lax` (Secure en producción).
Las reglas de permisos se validan con bucles `for` y bloques `if/elif/else` en
`app/services/permissions.py`, `app/middleware/auth_middleware.py` y las herramientas del agente.

### Puesta en marcha
```powershell
# 1. Genera el secreto y el hash del administrador ÚNICO (solo una vez)
.\.venv\Scripts\python.exe -m app.cli generate-secret
.\.venv\Scripts\python.exe -m app.cli hash-password

# 2. Añade a .env (gitignored):
#    AUTH_SECRET=<secreto generado>
#    ADMIN_USERNAME=admin
#    ADMIN_PASSWORD_HASH=<hash bcrypt generado>
#    MYSQL_USER=<usuario con permisos sobre popy_auth>
#    MYSQL_PASSWORD=<contraseña>

# 3. Arranca: la BD y las tablas se crean automáticamente, junto con el admin único
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
También puedes ejecutar `.\.venv\Scripts\python.exe -m app.cli init-db` para inicializar
la base sin arrancar el servidor. Consulta `docs/mysql_setup.sql` para crear un usuario
de app con privilegios mínimos.

### Política de acceso
| Ruta | Acceso |
|---|---|
| `/health`, `/api/auth/login`, `/api/auth/register`, `/`, `/static/*` | Público |
| `/api/payments/webhook` | Público (validado por firma de Wompi; imprescindible para ngrok) |
| `/demo`, `/chat`, `/chat/stream`, `/api/cart/*`, `/api/auth/me`, `/api/auth/logout`, `/api/payments/orders/{id}` | Usuario autenticado (carrito y pedidos propios) |
| `/docs`, `/redoc`, `/openapi.json`, `/chat/graph`, `/chat/tools`, `/api/auth/admin/*`, colección `Usuarios` | **Solo administrador** |

- **Registro público**: `POST /api/auth/register` crea siempre rol `user` (nunca se acepta `role` en el payload).
- **Un solo administrador**: columna generada `admin_slot` con índice `UNIQUE` en MySQL impide
  que exista un segundo admin incluso por acceso directo a la tabla.
- **IP**: se registra en `audit_logs` y se aplica rate limit de 5 intentos fallidos / 60 s por IP
  (sin bloqueo por IP). La cabecera `X-Forwarded-For` solo se considera si `TRUST_PROXY=true`.
- **Anti-inyección SQL**: todas las consultas usan placeholders `%s` de PyMySQL; el agente
  nunca construye SQL y sus argumentos se validan (rangos, longitud, colecciones en whitelist).
- **Auditoría**: `GET /api/auth/admin/audit?limit=100` muestra accesos denegados, logins y altas.
