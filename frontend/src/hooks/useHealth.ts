import { useQuery } from '@tanstack/react-query'
import { fetchHealth } from '../services/api'

export function useHealth() {
  const live = useQuery({
    queryKey: ['health', 'live'],
    queryFn: ({ signal }) => fetchHealth(false, signal),
    refetchInterval: 30_000,
  })
  const ready = useQuery({
    queryKey: ['health', 'ready'],
    queryFn: ({ signal }) => fetchHealth(true, signal),
    refetchInterval: 30_000,
  })
  return {
    live,
    ready,
    checking: live.isFetching || ready.isFetching,
    refresh: () => Promise.all([live.refetch(), ready.refetch()]),
  }
}
