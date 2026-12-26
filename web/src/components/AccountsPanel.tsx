import { useState } from 'react'
import { terminalOperation } from '../api/client'
import type {PublicSessionState} from '../api/types'

const labels: Record<string,string> = {
  bank:'101 存款', cash:'101 现金', company:'公司外勤经费', k_bank:'K 存款', k_cash:'K 现金', loan:'K 剩余车贷',
}

export function AccountsPanel({state,refresh}:{state:PublicSessionState;refresh:()=>Promise<void>}) {
  const [error,setError] = useState('')
  const [busy,setBusy] = useState(false)
  const book = state.accounts
  if (!book || !Object.keys(book.balances).length) return null
  return <details className="stack" style={{padding:12,border:'1px solid var(--border)',borderRadius:8}}>
    <summary style={{cursor:'pointer'}}>收支与月结 · {book.balances.company.toLocaleString()} eb 可用经费</summary>
    <div className="stack" style={{gap:8,marginTop:10,fontSize:12}}>
      {Object.entries(book.balances).map(([key,value])=><div key={key} style={{display:'flex',justifyContent:'space-between'}}>
        <span>{labels[key] ?? key}</span><strong>{value.toLocaleString()} eb</strong>
      </div>)}
      <form className="stack" style={{gap:6}} onSubmit={async event=>{
        event.preventDefault()
        if(busy) return
        const form = event.currentTarget
        const data = new FormData(form)
        setBusy(true);setError('')
        try {
          await terminalOperation(state.session_id,'post',String(data.get('account')),Number(data.get('amount')),String(data.get('reason')))
          form.reset()
          await refresh()
        } catch(e){ setError(String(e)) }
        finally {setBusy(false)}
      }}>
        <select className="select" aria-label="记账账户" name="account">
          {Object.keys(book.balances).filter(k=>k!=='loan').map(k=><option key={k} value={k}>{labels[k]}</option>)}
        </select>
        <input name="amount" className="input" type="number" required placeholder="收入为正，支出为负（eb）" />
        <input name="reason" className="input" required maxLength={160} placeholder="用途或依据" />
        <button className="btn btn-sm" disabled={busy}>确认记账</button>
      </form>
      {error && <div role="alert">{error}</div>}
      {book.entries.slice(-8).reverse().map((entry,i)=><div key={i}>{entry}</div>)}
    </div>
  </details>
}
