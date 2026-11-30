import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { Depth } from '../services/research'

type WorkspaceStore = {
  compactNavigation: boolean
  toggleNavigation: () => void
  defaultDepth: Depth
  defaultBudget: number | null
  setResearchDefaults: (depth: Depth, budget: number | null) => void
}

export const useWorkspace = create<WorkspaceStore>()(
  persist(
    (set) => ({
      compactNavigation: false,
      defaultDepth: 'standard',
      defaultBudget: null,
      setResearchDefaults: (defaultDepth, defaultBudget) =>
        set({ defaultDepth, defaultBudget }),
      toggleNavigation: () =>
        set((state) => ({ compactNavigation: !state.compactNavigation })),
    }),
    { name: 'thinkmesh-workspace' },
  ),
)
