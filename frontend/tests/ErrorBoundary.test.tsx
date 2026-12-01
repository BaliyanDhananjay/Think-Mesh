import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { ErrorBoundary } from '../src/components/ErrorBoundary'

function Broken(): never {
  throw new Error('Failed to fetch dynamically imported module')
}

it('shows a reload prompt instead of a blank page when a view fails', () => {
  vi.spyOn(console, 'error').mockImplementation(() => undefined)
  render(
    <ErrorBoundary>
      <Broken />
    </ErrorBoundary>,
  )
  expect(screen.getByRole('alert')).toHaveTextContent(
    'This page could not be displayed.',
  )
  expect(
    screen.getByRole('button', { name: 'Reload page' }),
  ).toBeInTheDocument()
})
