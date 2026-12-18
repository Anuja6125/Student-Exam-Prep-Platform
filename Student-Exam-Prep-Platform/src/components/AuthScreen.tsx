import { FormEvent, useState } from 'react'
import { supabase } from '../lib/supabase'

export default function AuthScreen() {
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [infoMsg, setInfoMsg] = useState<string | null>(null)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setErrorMsg(null)
    setInfoMsg(null)
    setLoading(true)

    try {
      if (mode === 'login') {
        const { error } = await supabase.auth.signInWithPassword({
          email: email.trim(),
          password,
        })
        if (error) {
          setErrorMsg(error.message)
        }
      } else {
        const { data, error } = await supabase.auth.signUp({
          email: email.trim(),
          password,
        })
        if (error) {
          setErrorMsg(error.message)
        } else if (!data.session) {
          setInfoMsg('Account created. Check your email to confirm your address, then sign in.')
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Authentication failed.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="page" style={{ maxWidth: 440, margin: '48px auto' }}>
      <section className="card" style={{ padding: 24 }}>
        <h1 style={{ marginTop: 0, marginBottom: 6 }}>SEPP Student Platform</h1>
        <p className="subtitle" style={{ marginBottom: 20 }}>
          {mode === 'login' ? 'Sign in to continue to your dashboard' : 'Create a student account'}
        </p>

        {errorMsg && (
          <div className="error-banner" role="alert" style={{ marginBottom: 14 }}>
            {errorMsg}
          </div>
        )}
        {infoMsg && (
          <div className="badge badge-ok" style={{ display: 'block', marginBottom: 14, padding: 10 }}>
            {infoMsg}
          </div>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} style={{ display: 'grid', gap: 12 }}>
          <label style={{ display: 'grid', gap: 4 }}>
            <span>Email</span>
            <input
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="student@example.com"
              style={{ padding: '8px 10px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            />
          </label>

          <label style={{ display: 'grid', gap: 4 }}>
            <span>Password</span>
            <input
              type="password"
              required
              minLength={6}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              style={{ padding: '8px 10px', borderRadius: 6, border: '1px solid #cbd5e1' }}
            />
          </label>

          <button type="submit" className="btn" disabled={loading} style={{ marginTop: 6 }}>
            {loading ? 'Please wait...' : mode === 'login' ? 'Sign In' : 'Create Account'}
          </button>
        </form>

        <div style={{ marginTop: 16, textAlign: 'center' }}>
          <button
            type="button"
            className="tab-btn"
            onClick={() => {
              setMode(mode === 'login' ? 'signup' : 'login')
              setErrorMsg(null)
              setInfoMsg(null)
            }}
          >
            {mode === 'login' ? 'Need an account? Sign up' : 'Already have an account? Sign in'}
          </button>
        </div>
      </section>
    </main>
  )
}
