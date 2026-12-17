type IconProps = { size?: number };

export function LogoMark({ size = 22 }: IconProps) {
  return <svg width={size} height={size} viewBox="0 0 26 26" fill="none" aria-hidden="true">
    <path d="M6.8 9.1L12.2 5.9M15.5 7.2L20 17.8M7 12.8L17.8 19.5M5.5 14L5.1 19" stroke="currentColor" strokeWidth="1.6" />
    <circle cx="14" cy="5" r="2.6" stroke="currentColor" strokeWidth="1.6" />
    <circle cx="5.8" cy="11.4" r="2.6" fill="currentColor" stroke="currentColor" strokeWidth="1.6" />
    <circle cx="5" cy="21" r="2" stroke="currentColor" strokeWidth="1.6" />
    <circle cx="20.4" cy="20" r="3.1" stroke="currentColor" strokeWidth="1.6" />
  </svg>;
}

export function SearchIcon({ size = 15 }: IconProps) {
  return <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="7" cy="7" r="4.75" stroke="currentColor" strokeWidth="1.5" />
    <path d="M10.5 10.5L14 14" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
  </svg>;
}

export function FilterIcon({ size = 14 }: IconProps) {
  return <svg width={size} height={size} viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M2 4h12M4.5 8h7M7 12h2" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
  </svg>;
}

export function AlertIcon({ size = 28 }: IconProps) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <circle cx="12" cy="12" r="9.25" stroke="currentColor" strokeWidth="1.5" />
    <path d="M12 7.5v5.25" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" />
    <circle cx="12" cy="16.25" r="1.1" fill="currentColor" />
  </svg>;
}
