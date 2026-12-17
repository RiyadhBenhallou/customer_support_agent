import { useCallback, useEffect, useState } from "react"

import { api, getStoredToken, setStoredToken } from "@/lib/api"
import { DashboardView } from "@/components/dashboard-view"
import { LoginView } from "@/components/login-view"

export function App() {
  const [username, setUsername] = useState<string | null>(null)
  const [checking, setChecking] = useState(true)

  const handleLogout = useCallback(() => {
    setStoredToken(null)
    setUsername(null)
  }, [])

  useEffect(() => {
    const token = getStoredToken()
    if (!token) {
      setChecking(false)
      return
    }
    api
      .me(handleLogout)
      .then((res) => setUsername(res.username))
      .catch(() => {
        setStoredToken(null)
        setUsername(null)
      })
      .finally(() => setChecking(false))
  }, [handleLogout])

  if (checking) {
    return (
      <div className="bg-background text-muted-foreground flex min-h-svh items-center justify-center text-sm">
        Loading...
      </div>
    )
  }

  if (!username) {
    return <LoginView onSuccess={(user) => setUsername(user)} />
  }

  return <DashboardView username={username} onLogout={handleLogout} />
}

export default App
