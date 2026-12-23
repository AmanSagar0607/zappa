'use client';

import { useId, useState } from 'react';
import Link from 'next/link';
import { format, parseISO, isValid } from 'date-fns';
import { Calendar } from '@/components/ui/calendar';
import { Popover, PopoverTrigger, PopoverContent } from '@/components/ui/popover';
import { ArrowLeft, CalendarDays, RefreshCw, Share2 } from 'lucide-react';
import { Filters } from '@/components/reui/filters/filters';
import { createFilterQuery, createFilterRule, flattenFilterRules } from '@/components/reui/filters/filters-query';
import type { FilterField, FilterQuery } from '@/components/reui/filters/filters-types';
import { invalidCustomRange, type AttributionModel, type Preset, type Range } from './reporting';
import s from './sections.module.css';

type Props = {
  projectId?: string;
  preset: Preset; range: Range; draft: Range; model: AttributionModel; conversionEvent: string;
  onPresetChange: (preset: Preset) => void; onDraftChange: (draft: Range) => void;
  onApplyRange: () => void; onModelChange: (model: AttributionModel) => void;
  onConversionEventChange: (value: string) => void; onRefresh?: () => void;
  refreshing?: boolean; lastEventAt?: string | null;
};
const periods = [
  {value:'today',label:'Today'}, {value:'yesterday',label:'Yesterday'},
  {value:'7',label:'7 days'}, {value:'30',label:'30 days'},
  {value:'90',label:'90 days'}, {value:'custom',label:'Custom'},
];
const models = [
  {value:'first_touch',label:'First touch'}, {value:'last_touch',label:'Last touch'},
  {value:'last_non_direct',label:'Last non-direct'},
];
const fields: FilterField[] = [
  {id:'period',label:'Period',type:'select',className:s.reportFilterEditor,options:periods,operators:[{value:'is',label:'is'}]},
  {id:'model',label:'Model',type:'select',className:s.reportFilterEditor,options:models,operators:[{value:'is',label:'is'}]},
  {id:'conversion',label:'Conversion event',type:'text',className:s.reportFilterEditor,operators:[{value:'is',label:'is'}]},
];
const scalar = (value: unknown) => Array.isArray(value) ? String(value[0] ?? '') : String(value ?? '');

function ReportDatePicker({ label, value, max, onChange }: {
  label: string; value: string; max: string; onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const labelId = useId();
  const parsed = parseISO(value);
  const selected = isValid(parsed) ? parsed : undefined;
  return <div className={s.datePickerField}>
    <span id={labelId}>{label}</span>
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button type="button" className={s.datePickerTrigger} aria-label={label} aria-describedby={labelId}>
          {selected ? format(selected, 'MMM d, yyyy') : 'Choose date'}<CalendarDays size={14} aria-hidden="true" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className={s.dateCalendar}>
        <Calendar captionLayout="dropdown" mode="single" selected={selected} defaultMonth={selected} disabled={{ after: parseISO(max) }}
          onSelect={date => {
            if (!date) return;
            onChange(format(date, 'yyyy-MM-dd'));
            setOpen(false);
          }} />
      </PopoverContent>
    </Popover>
  </div>;
}

export default function ReportToolbar(props: Props) {
  const {preset,range,draft,model,conversionEvent,onPresetChange,onDraftChange,onApplyRange,
    onModelChange,onConversionEventChange,onRefresh,refreshing=false,lastEventAt}=props;
  const query = createFilterQuery<unknown>([
    createFilterRule({id:'period',path:['period'],operator:'is',value:[preset]}),
    createFilterRule({id:'model',path:['model'],operator:'is',value:[model]}),
    ...(conversionEvent ? [createFilterRule({id:'conversion',path:['conversion'],operator:'is',value:conversionEvent})] : []),
  ]);
  const change = (next: FilterQuery) => {
    const rules = flattenFilterRules(next);
    const period = scalar(rules.findLast(rule=>rule.path[0]==='period')?.value) || '30';
    const attribution = scalar(rules.findLast(rule=>rule.path[0]==='model')?.value) || 'first_touch';
    const conversion = scalar(rules.findLast(rule=>rule.path[0]==='conversion')?.value);
    if (periods.some(option=>option.value===period) && period!==preset) onPresetChange(period as Preset);
    if (models.some(option=>option.value===attribution) && attribution!==model) onModelChange(attribution as AttributionModel);
    if (conversion!==conversionEvent) onConversionEventChange(conversion.trim());
  };
  return <>
    <Link href="/dashboard/home" className={s.backToDashboard}><ArrowLeft size={16} aria-hidden="true" />Back to dashboard</Link>
    <section className={s.toolbar} aria-label="Report controls">
    <div className={s.toolbarRow}>
      <Filters fields={fields} query={query} onQueryChange={change}
        fieldPickerClassName={s.reportFilterEditor}
        menuClassName={s.reportFilterEditor}
        onBeforeQueryChange={(next, details) => {
          if (details.reason === 'duplicate' || details.reason === 'negate') return false;
          const rules = flattenFilterRules(next);
          return new Set(rules.map(rule => rule.path[0])).size === rules.length
            && rules.every(rule => rule.operator === 'is' && !rule.negated);
        }} />
      {onRefresh && <button className={s.refreshIconButton} type="button" onClick={onRefresh} disabled={refreshing} aria-label="Refresh analytics"><RefreshCw aria-hidden="true" className={refreshing?s.spinning:undefined}/></button>}
      {props.projectId && <a className={s.refreshIconButton} href={`/dashboard/projects/${encodeURIComponent(props.projectId)}/sharing`} aria-label="Manage project sharing" title="Share insights"><Share2 size={16} aria-hidden="true" /></a>}
      {lastEventAt && isValid(parseISO(lastEventAt)) && <div className={s.filterStatus}><time dateTime={lastEventAt} title={`Last event · ${format(parseISO(lastEventAt), 'd MMMM yyyy, p zzzz')}`} aria-live="polite">Last event {format(parseISO(lastEventAt), 'd MMM, h:mm aaa')}</time></div>}


    </div>
    {preset==='custom' && <div className={s.customRange}>
      <ReportDatePicker label="From" value={draft.start} max={draft.end < new Date().toISOString().slice(0,10) ? draft.end : new Date().toISOString().slice(0,10)} onChange={start => onDraftChange({...draft,start})} />
      <ReportDatePicker label="To" value={draft.end} max={new Date().toISOString().slice(0,10)} onChange={end => onDraftChange({...draft,end})} />
      <button type="button" disabled={invalidCustomRange(draft)} onClick={onApplyRange}>Apply dates</button>
      {invalidCustomRange(draft) && <span className={s.rangeError}>Choose up to 90 UTC calendar days ending no later than today.</span>}
    </div>}
  </section></>;
}
