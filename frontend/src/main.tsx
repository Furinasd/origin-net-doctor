import React, { lazy, Suspense, useEffect, useState } from 'react'
import ReactDOM from 'react-dom/client'
import Home from './Home'
import './styles.css'
import './home.css'

const Workbench = lazy(() => import('./App'))
const isAdvanced = () => ['#overview','#devices','#history','#lab','#settings'].includes(location.hash)
function Root(){
  const [advanced,setAdvanced] = useState(isAdvanced)
  useEffect(()=>{
    const changed=()=>{setAdvanced(isAdvanced()); window.scrollTo(0,0)}
    window.addEventListener('hashchange',changed)
    return ()=>window.removeEventListener('hashchange', changed)
  },[])
  return advanced
    ? <Suspense fallback={<div className="app-loading">正在打开高级诊断…</div>}><Workbench/></Suspense>
    : <Home/>
}
ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><Root/></React.StrictMode>)
