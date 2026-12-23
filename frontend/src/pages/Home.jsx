import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import ProjectPicker from '../components/common/ProjectPicker'
import Setup from '../components/common/Setup'
import { AskQuestion, useAiHelp } from '../components/common/AiHelp'
import { ThisWeek } from '../components/common/Routine'
import { day, inHundred, useLoad, useReadyProject } from '../lib/api'

/** What we learned about your customers, and the one thing to do next. */
export default function Home({ startNew = false }) {
  const navigate = useNavigate()
  const { user } = useAuth()
  const [refreshed, setRefreshed] = useState(0)
  const { projects, project, pick, loading, error, reload } = useReadyProject()

  if (loading && !project) return <Loading />
  if (error) {
    return (
      <div className="page">
        <p role="alert" className="text-sm text-coral">{error}</p>
      </div>
    )
  }
  if (!project || startNew) {
    return (
      <div className="page">
        {user?.role === 'viewer' ? (
          <>
            <h1 className="page-title">Nothing to show yet</h1>
            <p className="page-sub">Someone on your team needs to add your customer data first.</p>
          </>
        ) : (
          <Setup
            onDone={(id) => {
              pick(id)
              reload()
              navigate('/')
            }}
            onCancel={project ? () => navigate('/') : undefined}
          />
        )}
      </div>
    )
  }
  return (
    <div className="page">
      <ProjectPicker
        projects={projects}
        value={project.id}
        onChange={pick}
        id="home-project"
        label="Looking at"
        className="mb-6"
      />
      <ThisWeek
        key={`week-${project.id}`}
        project={project}
        canWrite={user?.role !== 'viewer'}
        onRefreshed={() => setRefreshed((n) => n + 1)}
      />
      <Story key={`${project.id}-${refreshed}`} project={project} />
      {user?.role !== 'viewer' && (
        <p className="mt-12 pt-6 border-t border-mist text-sm text-muted">
          Got newer or different data?{' '}
          <Link to="/start" className="text-teal hover:underline">Upload another customer file</Link>
        </p>
      )}
    </div>
  )
}

function Loading() {
  return (
    <div className="page" aria-label="Loading">
      <div className="skeleton h-12 w-2/3 mb-4" />
      <div className="skeleton h-5 w-1/2 mb-10" />
      <div className="skeleton h-40 w-full" />
    </div>
  )
}

function Story({ project }) {
  const { data: story, loading, error } = useLoad(`/projects/${project.id}/story`)
  const lists = useLoad(`/projects/${project.id}/lists`)
  const record = useLoad(`/projects/${project.id}/track-record`).data
  const ai = useAiHelp()

  if (loading && !story) return <Loading />
  if (error) return <p role="alert" className="text-sm text-coral">{error}</p>
  if (!story.supported) {
    return (
      <>
        <h1 className="page-title">{project.name}</h1>
        <p className="page-sub">
          This one estimates a number, not a yes or no, so there&apos;s no summary here.{' '}
          <Link to={`/projects/${project.id}`} className="text-teal hover:underline">Open it</Link>
        </p>
      </>
    )
  }

  const { words, findings, giveaways } = story
  return (
    <>
      <header className="mb-8 max-w-3xl">
        {story.problem && <p className="mb-2 text-sm text-muted">You asked: “{story.problem}”</p>}
        <h1 className="page-title">
          {inHundred(story.rate)} in every 100 customers {words.past}.
        </h1>
        <p className="page-sub">
          That is {story.had_outcome.toLocaleString()} of the {story.customers.toLocaleString()} past
          customers you uploaded.
        </p>
      </header>

      <NextStep project={project} story={story} lists={lists} />

      <section className="mt-12" aria-labelledby="who-heading">
        <h2 id="who-heading" className="font-display text-xl font-semibold text-ink">
          Who {words.past.startsWith('were') ? 'it was' : words.past} most
        </h2>
        {findings.length === 0 ? (
          <p className="mt-2 text-sm text-muted max-w-2xl">
            No single detail in your file clearly separates the customers who {words.past} from the
            rest. Adding columns such as how often they buy, how long they&apos;ve been with you or
            complaints may help.
          </p>
        ) : (
          <>
            <p className="mt-1 text-sm text-muted max-w-2xl">
              The biggest differences between groups of your customers.
            </p>
            <ul className="mt-5 grid md:grid-cols-2 gap-4">
              {findings.map((f) => (
                <Finding key={f.column} finding={f} words={words} />
              ))}
            </ul>
            <p className="mt-4 text-sm text-muted max-w-2xl">
              These things go together. They don&apos;t prove that one causes the other, so test a
              change on some customers before making it for everyone.
            </p>
          </>
        )}
      </section>

      {ai && <AskQuestion projectId={project.id} words={words} />}

      <section className="mt-12 max-w-2xl" aria-labelledby="trust-heading">
        <h2 id="trust-heading" className="font-display text-xl font-semibold text-ink">
          Can you rely on it?
        </h2>
        <Trust story={story} />
        {record && <Record record={record} words={words} />}
        {giveaways.map((g) => (
          <p key={g} className="mt-3 text-sm text-[#f5b838]">
            Check the column “{g}”. It may only be filled in after the customer {words.past}, which
            would make the results look better than they are.{' '}
            <Link to={`/projects/${project.id}`} className="underline">Change the columns used</Link>
          </p>
        ))}
      </section>
    </>
  )
}

function Trust({ story }) {
  const { top_fifth: top, words, tested_on: tested, useful } = story
  if (!top) {
    return (
      <p className="mt-2 text-sm text-muted">
        This was set up before we checked for this.{' '}
        <Link to={`/projects/${story.project_id}`} className="text-teal hover:underline">Update it</Link>{' '}
        to see how well it does.
      </p>
    )
  }
  return (
    <>
      <p className="mt-2 text-ink leading-relaxed">
        {useful
          ? `Yes, as a guide to who needs attention first. `
          : `Not yet. It barely does better than guessing, so don't spend money based on it. `}
        We hid {tested?.toLocaleString()} past customers from it, then asked who was most likely to {words.present.replace(/^are /, 'be ')}. Of
        the fifth it put at the top, <strong>{inHundred(top.rate)} in 100</strong> really {words.past},
        compared with {inHundred(top.everyone)} in 100 overall.
      </p>
      <p className="mt-2 text-sm text-muted">
        It will still be wrong about many individual customers.
      </p>
    </>
  )
}

/** Real warnings checked against what really happened. */
function Record({ record: r, words }) {
  const verdict = {
    right: 'Our last warnings came true. ',
    wrong: 'Our last warnings did not come true, so be careful with the list. Training Knowa again on newer data may help. ',
    unclear: 'It is too close to say whether our last warnings came true. ',
  }[r.verdict]
  return (
    <p className="mt-4 text-ink leading-relaxed border-l-2 border-teal pl-4">
      {verdict}
      On {day(r.made_on)} we ranked your customers. Of the riskiest fifth of those nobody contacted,{' '}
      <strong>{inHundred(r.riskiest)} in 100</strong> {words.past} afterwards, compared with{' '}
      {inHundred(r.rest)} in 100 of the rest.
    </p>
  )
}

function Finding({ finding: f, words }) {
  return (
    <li className="surface p-5">
      <h3 className="text-sm font-semibold text-ink mb-3">{f.label}</h3>
      <Row group={f.highest} color="bg-coral" words={words} />
      <Row group={f.lowest} color="bg-teal" words={words} />
    </li>
  )
}

function Row({ group, color, words }) {
  return (
    <div className="mt-2">
      <div className="flex justify-between gap-3 text-sm">
        <span className="text-ink">{group.text}</span>
        <span className="text-muted tabular-nums shrink-0">
          {inHundred(group.rate)} in 100 {words.past.startsWith('were') ? '' : words.past}
        </span>
      </div>
      <div className="mt-1 h-2 bg-mist rounded-sm overflow-hidden" aria-hidden="true">
        <div className={`h-full ${color}`} style={{ width: `${Math.max(1, group.rate * 100)}%` }} />
      </div>
    </div>
  )
}

/** Exactly one thing to do, worked out from how far along they are. */
function nextStep({ story, run }) {
  if (story.direction !== 'prevent') {
    return {
      title: 'Use these differences to decide who to approach',
      text: 'Contact lists only cover things you want less of for now, such as customers leaving.',
    }
  }
  if (!run) {
    return {
      title: 'Find out who to contact today',
      text: `Knowa can rank the customers in the file you set up with${story.repeats ? '' : ` who haven't ${story.words.past.replace(/^were /, 'been ')}`}. You get who to contact first and why. Link the sheet you keep them in and the list updates every week.`,
      to: '/customers',
      button: 'Show who to contact',
    }
  }
  const { treat, holdout } = run.groups
  const total = treat.customers + holdout.customers
  const known = treat.outcomes + holdout.outcomes
  const left = treat.customers - run.acted_on
  const mostlyKnown = known >= 0.8 * total
  if (known > 0 && mostlyKnown) {
    return {
      title: 'See whether contacting people worked',
      text: `You've recorded what happened to ${known.toLocaleString()} of ${total.toLocaleString()} customers.`,
      to: '/results',
      button: 'See the result',
    }
  }
  if (treat.customers === 0) {
    return {
      title: 'Your last list has nobody on it',
      text: 'Open it to see why and what to change.',
      to: '/customers',
      button: 'Open the list',
    }
  }
  if (run.window_closed) {
    return {
      title: 'Tell us what happened',
      text: `It's time to check who ${story.words.past}, including the customers you left alone. So far you've recorded ${known.toLocaleString()} of ${total.toLocaleString()}.`,
      to: '/customers',
      button: 'Record what happened',
    }
  }
  if (left > 0) {
    return {
      shownAbove: true, // the weekly card already says this
      title: `${left.toLocaleString()} customer${left === 1 ? '' : 's'} to contact`,
      text: `From your list “${run.name}”. Start at the top: they matter most.`,
      to: '/customers',
      button: 'Open the list',
    }
  }
  return {
    title: `Nothing to do until ${day(run.window_ends_at)}`,
    text: `You've contacted everyone on “${run.name}”. After that date, come back and record who ${story.words.past}.`,
    to: '/follow-ups',
    button: 'See your follow-ups',
  }
}

function NextStep({ project, story, lists }) {
  if (lists.loading && !lists.data) return <div className="skeleton h-32 w-full" />
  const step = nextStep({ story, run: lists.data?.[0] })
  if (step.shownAbove) return null
  return (
    <section
      className="border border-teal/40 bg-teal-soft/25 rounded-control p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-5"
      aria-labelledby="next-heading"
    >
      <div>
        <p className="text-sm text-teal font-medium">Next step</p>
        <h2 id="next-heading" className="font-display text-xl font-semibold text-ink mt-1">{step.title}</h2>
        <p className="text-sm text-muted mt-1 max-w-xl">{step.text}</p>
      </div>
      {step.to && (
        <Link to={`${step.to}?project=${project.id}`} className="btn-primary shrink-0">
          {step.button} <ArrowRight size={15} />
        </Link>
      )}
    </section>
  )
}
