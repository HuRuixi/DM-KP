import { useEffect, useState } from 'react'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { getHealth } from '../api/client'
import type { HealthResponse } from '../api/types'

interface LayoutProps {
  children: React.ReactNode
  tabletop?: boolean
}

export function Layout({ children, tabletop = false }: LayoutProps) {
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [healthError, setHealthError] = useState(false)
  const location = useLocation()

  useEffect(() => {
    let active = true
    const load = () => {
      getHealth()
        .then((res) => {
          if (!active) return
          setHealth(res)
          setHealthError(false)
        })
        .catch(() => {
          if (!active) return
          setHealthError(true)
        })
    }
    load()
    const timer = window.setInterval(load, 30000)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [location.pathname])

  let dotClass = 'health-dot'
  let statusText = '检测中...'
  if (healthError) {
    dotClass = 'health-dot err'
    statusText = '后端离线'
  } else if (health) {
    if (health.fake) {
      dotClass = 'health-dot fake'
      statusText = '模拟引擎'
    } else if (health.llm_configured) {
      dotClass = 'health-dot ok'
      statusText = health.model || 'LLM 就绪'
    } else {
      dotClass = 'health-dot err'
      statusText = '未配置 Key'
    }
  }

  return (
    <div className={tabletop ? 'app-shell app-shell--tabletop' : 'app-shell'}>
      <header className="topbar">
        <div className="row" style={{ gap: 20 }}>
          <Link to="/" className="topbar-brand">
            <span className="brand-mark">D20</span>
            <span>DM-KP 跑团台</span>
            <span className="brand-sub">SOLO</span>
          </Link>
          <nav className="topbar-nav">
            <NavLink to="/" end className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
              大厅
            </NavLink>
            <NavLink to="/new" className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
              开团
            </NavLink>
            <NavLink to="/cards" className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
              角色卡
            </NavLink>
            <NavLink to="/studio" className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
              工坊
            </NavLink>
            <NavLink to="/settings" className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
              设置
            </NavLink>
          </nav>
        </div>

        <div className="topbar-right">
          <Link to="/settings" className="health-pill" title="点击查看或修改 LLM 配置">
            <span className={dotClass} />
            <span>{statusText}</span>
          </Link>
        </div>
      </header>

      {children}
    </div>
  )
}
