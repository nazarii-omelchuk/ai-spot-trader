import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { fetchHealth, fetchSystemStatus } from '../api'
import { usePolling } from '../hooks/usePolling'
import { useAuth } from '../context/AuthContext'
import Icon, { type IconName } from './Icon'

const NAV: { to: string; label: string; icon: IconName; group: string }[] = [
  { to: '/', label: 'Огляд', icon: 'grid', group: 'ТЕРМІНАЛ' },
  { to: '/positions', label: 'Позиції', icon: 'wallet', group: 'ТЕРМІНАЛ' },
  { to: '/history', label: 'Історія угод', icon: 'history', group: 'ТЕРМІНАЛ' },
  { to: '/scanner', label: 'Сканер ринку', icon: 'scan', group: 'ІНСТРУМЕНТИ' },
  { to: '/backtest', label: 'Бектест', icon: 'flask', group: 'ІНСТРУМЕНТИ' },
  { to: '/analytics', label: 'Аналітика', icon: 'chart', group: 'ІНСТРУМЕНТИ' },
  { to: '/settings', label: 'Налаштування', icon: 'settings', group: 'СИСТЕМА' },
]

export default function Layout() {
  const { username, logout } = useAuth()
  const health = usePolling(fetchHealth, 15000)
  const system = usePolling(fetchSystemStatus, 10000)
  const { pathname } = useLocation()
  const [menuOpen, setMenuOpen] = useState(false)
  const [now, setNow] = useState(new Date())
  const menuButton = useRef<HTMLButtonElement>(null)
  const sidebar = useRef<HTMLElement>(null)
  const mainShell = useRef<HTMLDivElement>(null)
  const focusAfterClose = useRef<HTMLElement | null>(null)
  const lastPath = useRef(pathname)
  useEffect(() => {
    if (lastPath.current !== pathname && menuOpen)
      focusAfterClose.current = document.getElementById('main-content')
    lastPath.current = pathname
    setMenuOpen(false)
  }, [pathname])
  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 761px)')
    const closeOnDesktop = () => {
      if (desktop.matches) setMenuOpen(false)
    }
    desktop.addEventListener('change', closeOnDesktop)
    return () => desktop.removeEventListener('change', closeOnDesktop)
  }, [])
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60000)
    return () => window.clearInterval(timer)
  }, [])
  useEffect(() => {
    if (!menuOpen) return
    focusAfterClose.current = menuButton.current
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    mainShell.current?.setAttribute('inert', '')
    sidebar.current?.querySelector<HTMLButtonElement>('button')?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMenuOpen(false)
        menuButton.current?.focus()
      }
      if (e.key !== 'Tab') return
      const elements = sidebar.current?.querySelectorAll<HTMLElement>('a, button')
      if (!elements?.length) return
      const first = elements[0],
        last = elements[elements.length - 1]
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = previous
      mainShell.current?.removeAttribute('inert')
      document.removeEventListener('keydown', onKey)
      const target = window.matchMedia('(min-width: 761px)').matches
        ? document.getElementById('main-content')
        : focusAfterClose.current
      target?.focus()
    }
  }, [menuOpen])
  const backendOk = !health.error && health.data?.status === 'ok'
  const mode = !system.error ? system.data?.bot.mode : null
  const current = NAV.find((item) => item.to === pathname)
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Перейти до вмісту
      </a>
      {menuOpen && (
        <button
          className="sidebar-backdrop"
          aria-label="Закрити меню"
          tabIndex={-1}
          onClick={() => {
            setMenuOpen(false)
            menuButton.current?.focus()
          }}
        />
      )}
      <aside
        ref={sidebar}
        id="main-navigation"
        className={`sidebar ${menuOpen ? 'is-open' : ''}`}
        role={menuOpen ? 'dialog' : undefined}
        aria-modal={menuOpen || undefined}
        aria-label="Головна навігація"
      >
        <NavLink to="/" className="brand">
          <span className="brand-mark">
            <Icon name="activity" size={23} />
          </span>
          <span>
            spot<span className="brand-light">trader</span>
            <span className="brand-subtitle">AI TRADING TERMINAL</span>
          </span>
        </NavLink>
        <button
          className="icon-button mobile-close"
          aria-label="Закрити меню"
          onClick={() => {
            setMenuOpen(false)
            menuButton.current?.focus()
          }}
        >
          <Icon name="close" />
        </button>
        <div className="workspace-label">
          <span className="exchange-mark">◇</span>
          <div>
            Binance Spot<small>Торговий простір</small>
          </div>
        </div>
        <nav className="sidebar-nav">
          {['ТЕРМІНАЛ', 'ІНСТРУМЕНТИ', 'СИСТЕМА'].map((group) => (
            <div className="nav-group" key={group}>
              <p className="nav-group-label">{group}</p>
              {NAV.filter((item) => item.group === group).map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.to === '/'}
                  className={({ isActive }) => `nav-item ${isActive ? 'is-active' : ''}`}
                >
                  <Icon name={item.icon} size={19} />
                  <span>{item.label}</span>
                  <span className="nav-active-dot" />
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-note">
          <Icon name="shield" size={21} />
          <strong>
            {mode === 'live'
              ? 'Live Trading'
              : mode === 'paper'
                ? 'Простір для практики'
                : 'Ваш торговий простір'}
          </strong>
          <p>
            {mode === 'live'
              ? 'Активна торгівля реальними коштами.'
              : mode === 'paper'
                ? 'Перевіряйте стратегії в режимі Paper Trading.'
                : 'Стан торгівлі з’явиться після з’єднання.'}
          </p>
          <NavLink to="/settings">
            Налаштувати <Icon name="arrow-up-right" size={14} />
          </NavLink>
        </div>
        <div className="sidebar-user">
          <span className="user-avatar">{username?.slice(0, 1).toUpperCase() || 'T'}</span>
          <div>
            <strong>{username || 'Трейдер'}</strong>
            <small>Локальний акаунт</small>
          </div>
          <button
            className="icon-button"
            title="Вийти з акаунта"
            aria-label="Вийти з акаунта"
            onClick={() => void logout()}
          >
            <Icon name="logout" size={18} />
          </button>
        </div>
      </aside>
      <div ref={mainShell} className="main-shell">
        <header className="topbar">
          <div className="flex items-center gap-3">
            <button
              ref={menuButton}
              className="icon-button mobile-menu"
              aria-label="Відкрити меню"
              aria-expanded={menuOpen}
              aria-controls="main-navigation"
              onClick={() => setMenuOpen(true)}
            >
              <Icon name="menu" />
            </button>
            <span className="breadcrumb-root">Термінал</span>
            <Icon name="chevron-right" size={13} />
            <span className="breadcrumb-current">{current?.label ?? 'Огляд'}</span>
          </div>
          <div className="topbar-meta">
            <span className={`connection-label ${backendOk ? '' : 'connection-offline'}`}>
              <span className="status-dot" />
              {health.loading ? 'З’єднання…' : backendOk ? 'Систему підключено' : 'Немає з’єднання'}
            </span>
            {mode && (
              <span className={`badge ${mode === 'live' ? 'badge-danger' : 'badge-neutral'}`}>
                <span className="status-dot" />
                {mode === 'paper' ? 'Paper Trading' : 'Live Trading'}
              </span>
            )}
            <span className="topbar-date">
              {now.toLocaleDateString('uk-UA', {
                day: 'numeric',
                month: 'short',
                timeZone: 'Europe/Kyiv',
              })}
            </span>
          </div>
        </header>
        <main id="main-content" className="main-content" tabIndex={-1}>
          <Outlet />
        </main>
        <footer className="app-footer">
          <span>
            AI Spot Trader <span className="footer-separator">/</span> Binance Spot
          </span>
          <span>
            Час інтерфейсу · Київ <span className="footer-separator">/</span> v
            {system.data?.app_version ?? '—'}
          </span>
        </footer>
      </div>
    </div>
  )
}
