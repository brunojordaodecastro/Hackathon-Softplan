// Ícones de traço simples (24x24), herdando a cor do texto.
function Icon({ size = 20, children, ...rest }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {children}
    </svg>
  )
}

export const IconLayers = (p) => (
  <Icon {...p}>
    <path d="m12 3 9 4.5-9 4.5-9-4.5L12 3Z" />
    <path d="m3 12 9 4.5 9-4.5" />
    <path d="m3 16.5 9 4.5 9-4.5" />
  </Icon>
)

export const IconUpload = (p) => (
  <Icon {...p}>
    <path d="M12 15V4" />
    <path d="m7 9 5-5 5 5" />
    <path d="M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4" />
  </Icon>
)

export const IconFile = (p) => (
  <Icon {...p}>
    <path d="M14 3H7a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1V7l-4-4Z" />
    <path d="M14 3v4h4" />
  </Icon>
)

export const IconCheck = (p) => (
  <Icon {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="m8 12.5 2.8 2.8L16 9.5" />
  </Icon>
)

export const IconAlert = (p) => (
  <Icon {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7.5v5.5" />
    <path d="M12 16.5v.01" />
  </Icon>
)

export const IconError = (p) => (
  <Icon {...p}>
    <circle cx="12" cy="12" r="9" />
    <path d="m9 9 6 6M15 9l-6 6" />
  </Icon>
)

export const IconNoGeometry = (p) => (
  <Icon {...p}>
    <path d="M4 7.5 12 4l8 3.5v9L12 20l-8-3.5v-9Z" strokeDasharray="2.5 2.5" />
    <path d="m3 3 18 18" />
  </Icon>
)

export const IconHome = (p) => (
  <Icon {...p}>
    <path d="M3 11 12 4l9 7" />
    <path d="M5 9.5V20h14V9.5" />
    <path d="M10 20v-5h4v5" />
  </Icon>
)

export const IconBot = (p) => (
  <Icon {...p}>
    <rect x="4.5" y="8" width="15" height="11" rx="2.5" />
    <path d="M12 4v4" />
    <path d="M9.5 13v.01M14.5 13v.01" strokeWidth="2.6" />
    <path d="M9.5 16h5" />
  </Icon>
)

export const IconSend = (p) => (
  <Icon {...p}>
    <path d="M5 12 3.5 4.5 20.5 12 3.5 19.5 5 12Zm0 0h7" />
  </Icon>
)

export const IconExtent = (p) => (
  <Icon {...p}>
    <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />
  </Icon>
)

export const IconPlus = (p) => (
  <Icon {...p}>
    <path d="M12 5v14M5 12h14" />
  </Icon>
)

export const IconMinus = (p) => (
  <Icon {...p}>
    <path d="M5 12h14" />
  </Icon>
)

const STATUS_ICON = {
  pendente: { Component: IconAlert, tone: 'erro', label: 'Pendência cadastral' },
  alerta: { Component: IconNoGeometry, tone: 'alerta', label: 'Alerta de mapa' },
  passou: { Component: IconCheck, tone: 'ok', label: 'Passou nas regras testadas' },
}

// Ícone colorido do estado do imóvel; a cor nunca aparece sozinha.
export function StatusIcon({ status, size = 18 }) {
  const { Component, tone, label } = STATUS_ICON[status] ?? STATUS_ICON.passou
  return (
    <span className={`status-icone ${tone}`} title={label}>
      <Component size={size} />
      <span className="sr-only">{label}</span>
    </span>
  )
}
