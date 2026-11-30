import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight, Send } from 'lucide-react'
import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { session } from '../hooks/useSession'
import { errorText, post } from '../services/research'
import type {
  ConversationMessage,
  FollowupTurn,
  Job,
} from '../services/research'
import { QueryState, citationPath } from './ResearchArtifacts'

export default function Followup({ job, owner }: { job: Job; owner: string }) {
  const cache = useQueryClient()
  const key = ['private', 'conversation', owner, job.id]
  const path = `/research/${job.id}`
  const [question, setQuestion] = useState('')
  const pendingRequest = useRef<{ question: string; request_id: string }>(null)
  const conversation = useQuery({
    queryKey: key,
    queryFn: ({ signal }) =>
      session.json<ConversationMessage[]>(`${path}/conversation`, { signal }),
  })
  const ask = useMutation({
    mutationFn: (body: { question: string; request_id: string }) =>
      session.json<FollowupTurn>(`${path}/followup`, post(body)),
    onSuccess: async (turn) => {
      await cache.cancelQueries({ queryKey: key })
      cache.setQueryData<ConversationMessage[]>(key, (previous = []) => {
        const messages = new Map(
          previous.map((message) => [message.id, message]),
        )
        for (const message of [turn.question, turn.answer])
          messages.set(message.id, message)
        return [...messages.values()].slice(-100)
      })
      pendingRequest.current = null
      setQuestion('')
      void cache.invalidateQueries({ queryKey: key })
    },
  })
  const canAsk =
    job.status === 'completed' || job.status === 'needs_human_review'

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = question.trim()
    if (text.length < 3 || !canAsk || ask.isPending || !conversation.isSuccess)
      return
    const body =
      pendingRequest.current?.question === text
        ? pendingRequest.current
        : { question: text, request_id: crypto.randomUUID() }
    pendingRequest.current = body
    ask.mutate(body)
  }

  return (
    <section className="followup" aria-labelledby="followup-title">
      <h2 className="section-title" id="followup-title">
        Follow-up questions
      </h2>
      <QueryState
        pending={conversation.isPending}
        failure={conversation.error}
        retry={() => void conversation.refetch()}
      >
        {conversation.data?.length ? (
          <ol
            className="artifact-list evidence-list"
            aria-label="Conversation"
            aria-live="polite"
          >
            {conversation.data.map((message) => (
              <li key={message.id} className={`conversation-${message.role}`}>
                <span className="eyebrow">
                  {message.role === 'user' ? 'YOUR QUESTION' : 'SAVED EVIDENCE'}
                </span>
                <p>{message.content}</p>
                {message.citations.map((citation, index) => (
                  <div key={citation.evidence_id}>
                    <blockquote>{citation.passage}</blockquote>
                    <Link
                      className="text-action"
                      to={citationPath(
                        citation.source_id,
                        citation.evidence_id,
                      )}
                    >
                      {index + 1}. {citation.source_title || 'Inspect evidence'}{' '}
                      <ArrowUpRight size={14} />
                    </Link>
                  </div>
                ))}
              </li>
            ))}
          </ol>
        ) : (
          <p className="panel-message">No follow-up questions yet.</p>
        )}
      </QueryState>
      {canAsk ? (
        <form className="research-form" onSubmit={submit}>
          <label>
            Question
            <textarea
              name="question"
              rows={3}
              minLength={3}
              maxLength={1000}
              required
              disabled={ask.isPending}
              value={question}
              onChange={(event) => {
                setQuestion(event.target.value)
                ask.reset()
              }}
            />
          </label>
          {ask.isError && (
            <p className="form-error" role="alert">
              {errorText(ask.error)}
            </p>
          )}
          <button
            className="primary-button"
            disabled={
              question.trim().length < 3 ||
              ask.isPending ||
              !conversation.isSuccess
            }
          >
            <Send size={15} />{' '}
            {ask.isPending ? 'Finding evidence' : 'Ask a question'}
          </button>
        </form>
      ) : (
        <p className="panel-message">
          A saved report is required to ask questions.
        </p>
      )}
    </section>
  )
}
