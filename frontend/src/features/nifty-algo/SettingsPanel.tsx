import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import {
  type ConfigurationResponse,
  type DataRecord,
  niftyKeys,
  readNifty,
  saveConfiguration,
} from './api'
import { describeError } from './errors'
import { KeySettings, settingLabel } from './KeySettings'
import { Failure, Loading, Section, Status } from './parts'

export function SettingsPanel() {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: [...niftyKeys.all, 'configuration'],
    queryFn: () => readNifty<ConfigurationResponse>('configuration'),
  })
  const [draft, setDraft] = useState<DataRecord | null>(null)
  const save = useMutation({
    mutationFn: saveConfiguration,
    onSuccess: () => {
      setDraft(null)
      queryClient.invalidateQueries({ queryKey: niftyKeys.all })
    },
  })
  const saved = query.data?.configuration
  const refused = save.error ? describeError(save.error).fields : []

  if (query.isPending)
    return (
      <Section title="Strategy settings">
        <Loading label="Loading settings" rows={6} />
      </Section>
    )
  if (query.error || !saved)
    return (
      <Failure error={query.error} onRetry={() => query.refetch()} retrying={query.isFetching}>
        {query.error ? null : 'Settings are not available yet. Try again.'}
      </Failure>
    )
  return (
    <div className="space-y-6">
      <KeySettings
        value={draft ?? saved}
        onChange={(next) => {
          setDraft(next)
          if (!save.isIdle) save.reset()
        }}
      />
      {save.error &&
        (refused.length ? (
          <Failure>
            These settings were not accepted: {[...new Set(refused.map(settingLabel))].join(', ')}.
            Correct them and save again.
          </Failure>
        ) : (
          <Failure error={save.error} />
        ))}
      <div className="sticky bottom-0 z-10 -mx-4 flex flex-wrap items-center gap-3 border-t bg-background px-4 py-3">
        <Button
          disabled={save.isPending}
          onClick={() =>
            save.mutate({ ...query.data, configuration: draft ?? saved } as ConfigurationResponse)
          }
        >
          {save.isPending ? 'Saving...' : 'Save configuration'}
        </Button>
        {draft && (
          <Button variant="outline" disabled={save.isPending} onClick={() => setDraft(null)}>
            Discard changes
          </Button>
        )}
        <Status>
          {save.isSuccess
            ? 'Configuration saved.'
            : draft
              ? 'Unsaved changes. Saving pauses new entries.'
              : 'Saving pauses new entries.'}
        </Status>
      </div>
    </div>
  )
}
