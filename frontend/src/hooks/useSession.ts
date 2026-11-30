import { create } from 'zustand'
import { createSession } from '../services/research'
import type { Account } from '../services/research'

export const useAccount = create<{ user: Account | null }>(() => ({
  user: null,
}))
export const session = createSession(() => useAccount.setState({ user: null }))

export async function signIn(email: string, password: string) {
  const user = await session.login(email, password)
  useAccount.setState({ user })
}

export async function signOut() {
  try {
    await session.logout()
  } finally {
    useAccount.setState({ user: null })
  }
}
