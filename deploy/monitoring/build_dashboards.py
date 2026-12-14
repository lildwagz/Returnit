#!/usr/bin/env python3
"""Writes the Grafana dashboards in grafana/dashboards/ (provisioned read-only by docker-compose.monitoring.yml).

Edit the panels here, run `python3 build_dashboards.py`, commit the JSON, then recreate Grafana on the server.
Every dashboard carries the tag "returnit", so each one links to the others (dropdown at the top right).
"""
import json
import os

DS = {'type': 'prometheus', 'uid': 'prometheus'}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'grafana', 'dashboards')
UPDOWN = [{'type': 'value', 'options': {'0': {'text': 'DOWN', 'color': 'red', 'index': 0},
                                        '1': {'text': 'UP', 'color': 'green', 'index': 1}}}]
APP = 'name=~"returnit-prod-.*"'
# cAdvisor sees containers as cgroups (Docker 29); container-info maps the cgroup id to the name.
CG = 'id=~"/system.slice/docker-.*"'
WARN_RETRY = [('custom.cellOptions', {'type': 'color-text'}), ('color', {'mode': 'thresholds'}), ('thresholds', {'mode': 'absolute', 'steps': [{'color': 'green', 'value': None}, {'color': 'orange', 'value': 1}]})]
WARN_ARCHIVED = [('custom.cellOptions', {'type': 'color-text'}), ('color', {'mode': 'thresholds'}), ('thresholds', {'mode': 'absolute', 'steps': [{'color': 'green', 'value': None}, {'color': 'red', 'value': 1}]})]
WARN_LATENCY = [('custom.cellOptions', {'type': 'color-text'}), ('color', {'mode': 'thresholds'}), ('thresholds', {'mode': 'absolute', 'steps': [{'color': 'green', 'value': None}, {'color': 'orange', 'value': 300}]})]
ALL = 'name=~"(returnit-prod|keuangan)-.*"'  # both products on this machine
NAMES = f'returnit_container_info{{{ALL}}}'


def named(expr):
    """Adds the container name to a cAdvisor series (joined on the cgroup id)."""
    return f'({expr} * on (id) group_left (name) {NAMES})'


# Caddy records a request once per handler it passes. Every site runs `headers` (import secure) except the bare-domain
# redirect, which only has static_response, so counting those two counts each request once. Each port is a named
# server (Caddyfile.tunnel): api, auth, dl, files, apex, monitor.
CADDY = 'handler=~"headers|static_response",server!~"srv[0-9]+"'


class Board:
    ds = DS  # data source of this board's panels
    tag, out, variables = 'returnit', OUT, ()  # Fome has its own folder and tag
    annotations, also = (), ()  # also: tags of other boards to link to
    time, refresh = 'now-24h', '1m'

    def logs(self, title, expr, w=24, h=10):
        self.panels.append({'id': len(self.panels) + 1, 'type': 'logs', 'title': title, 'datasource': self.ds,
                            'targets': [{'refId': 'A', 'datasource': self.ds, 'expr': expr, 'queryType': 'range'}],
                            'gridPos': self._place(w, h),
                            'options': {'showTime': True, 'wrapLogMessage': True, 'sortOrder': 'Descending',
                                        'enableLogDetails': True, 'showLabels': False, 'dedupStrategy': 'none'}})

    def __init__(self, uid, title, description):
        self.uid, self.title, self.description = uid, title, description
        self.panels, self.y, self.x, self.row_h = [], 0, 0, 0

    def _place(self, w, h):
        if self.x + w > 24:
            self.y, self.x, self.row_h = self.y + self.row_h, 0, 0
        pos = {'x': self.x, 'y': self.y, 'w': w, 'h': h}
        self.x += w
        self.row_h = max(self.row_h, h)
        return pos

    def row(self, title):
        if self.x:
            self.y, self.x, self.row_h = self.y + self.row_h, 0, 0
        self.panels.append({'id': len(self.panels) + 1, 'type': 'row', 'title': title, 'collapsed': False,
                            'gridPos': {'x': 0, 'y': self.y, 'w': 24, 'h': 1}, 'panels': []})
        self.y += 1

    def panel(self, kind, title, exprs, w=12, h=8, unit=None, legend=None, thresholds=None, base='green',
              mappings=None, minv=None, maxv=None, desc=None, decimals=None, stack=False, instant=False,
              legend_table=None, overrides=None, bars=None):
        exprs = [exprs] if isinstance(exprs, str) else exprs
        legend = [legend] if isinstance(legend, str) else legend
        # Loki reads queryType, Prometheus reads instant/range
        targets = [{'refId': chr(65 + i), 'datasource': self.ds, 'expr': e, 'legendFormat': legend[i] if legend else '__auto',
                    **({'instant': True, 'range': False} if instant else {}),
                    **({'queryType': 'instant' if instant else 'range'} if self.ds['type'] == 'loki' else {})}
                   for i, e in enumerate(exprs)]
        steps = [{'color': base, 'value': None}] + [{'color': c, 'value': v} for v, c in (thresholds or [])]
        d = {'thresholds': {'mode': 'absolute', 'steps': steps},
             'color': {'mode': 'thresholds' if kind in ('stat', 'gauge', 'bargauge') else 'palette-classic'}}
        for k, v in (('unit', unit), ('min', minv), ('max', maxv), ('decimals', decimals), ('mappings', mappings)):
            if v is not None:
                d[k] = v
        p = {'id': len(self.panels) + 1, 'type': kind, 'title': title, 'datasource': self.ds, 'targets': targets,
             'gridPos': self._place(w, h), 'fieldConfig': {'defaults': d, 'overrides': overrides or []}}
        if desc:
            p['description'] = desc
        if kind == 'stat':
            p['options'] = {'reduceOptions': {'calcs': ['lastNotNull'], 'fields': '', 'values': False},
                            'colorMode': 'background', 'graphMode': 'none' if mappings else 'area',
                            'textMode': 'value_and_name' if legend and '{{' in legend[0] else 'value', 'justifyMode': 'auto',
                            'orientation': 'auto', 'wideLayout': True}
        elif kind == 'bargauge':
            p['options'] = {'reduceOptions': {'calcs': ['lastNotNull'], 'fields': '', 'values': self.ds['type'] == 'loki'},
                            'displayMode': bars or 'gradient', 'orientation': 'horizontal', 'showUnfilled': True,
                            'valueMode': 'color', 'namePlacement': 'left', 'sizing': 'auto', 'minVizHeight': 16}
        else:
            legend_opts = {'displayMode': 'list', 'placement': 'bottom', 'showLegend': True}
            if legend_table:  # e.g. ['mean', 'max', 'lastNotNull'], sorted by the second one
                legend_opts = {'displayMode': 'table', 'placement': 'right', 'showLegend': True, 'calcs': legend_table,
                               'sortBy': {'mean': 'Mean', 'max': 'Max', 'lastNotNull': 'Last *'}[legend_table[1]], 'sortDesc': True}
            p['options'] = {'legend': legend_opts, 'tooltip': {'mode': 'multi', 'sort': 'desc'}}
            d['custom'] = {'lineWidth': 2, 'fillOpacity': 25 if stack else 10, 'showPoints': 'never', 'spanNulls': True,
                           'stacking': {'mode': 'normal' if stack else 'none', 'group': 'A'}}
        self.panels.append(p)

    def probe_table(self, title, sel, h, desc=None, cert=True):
        """One row per probe: status, history (bars, red when down), response time, 24 h uptime, certificate days."""
        by = 'max by (name)'
        q = [  # refId, expr, range query?
            ('A', f'{by} (probe_success{{{sel}}}) + 0.5', True),          # history: 1.5 when up, 0.5 when down
            ('B', f'{by} (probe_duration_seconds{{{sel}}})', True),        # response time
            ('C', f'{by} (avg_over_time(probe_success{{{sel}}}[24h])) * 100', False),
            ('E', f'{by} (probe_success{{{sel}}})', False),                # status now
        ]
        if cert:
            q.append(('D', f'{by} ((probe_ssl_earliest_cert_expiry{{{sel}}} - time()) / 86400)', False))
        targets = [{'refId': r, 'datasource': DS, 'expr': e, 'legendFormat': '__auto',
                    **({'range': True, 'instant': False, 'format': 'time_series'} if rng
                       else {'range': False, 'instant': True, 'format': 'table'})} for r, e, rng in q]
        rename = {'name': 'Endpoint', 'Value #E': 'Status', 'Trend #A': 'History', 'Trend #B': 'Response',
                  'Value #C': 'Uptime 24 h'}
        if cert:
            rename['Value #D'] = 'Certificate'
        order = ['Status', 'Endpoint', 'History', 'Response', 'Uptime 24 h'] + (['Certificate'] if cert else [])
        src = {v: k for k, v in rename.items()}

        def field(name, props):
            return {'matcher': {'id': 'byName', 'options': name}, 'properties': [{'id': k, 'value': v} for k, v in props]}

        def steps(*pairs):
            return {'mode': 'absolute', 'steps': [{'color': c, 'value': v} for v, c in pairs]}

        overrides = [
            field('Status', [('custom.cellOptions', {'type': 'color-text'}), ('custom.width', 90),
                             ('mappings', [{'type': 'value', 'options': {'0': {'text': '● DOWN', 'color': 'red', 'index': 0},
                                                                          '1': {'text': '● UP', 'color': 'green', 'index': 1}}}])]),
            field('Endpoint', [('custom.width', 200)]),
            field('History', [('custom.cellOptions', {'type': 'sparkline', 'hideValue': True}),
                              ('custom.drawStyle', 'bars'), ('custom.fillOpacity', 100), ('custom.lineWidth', 0),
                              ('custom.gradientMode', 'scheme'), ('color', {'mode': 'thresholds'}), ('min', 0), ('max', 1.5),
                              ('thresholds', steps((None, 'red'), (1, 'green')))]),
            field('Response', [('custom.cellOptions', {'type': 'sparkline'}), ('unit', 's'), ('custom.width', 220),
                               ('color', {'mode': 'fixed', 'fixedColor': 'blue'})]),
            field('Uptime 24 h', [('unit', 'percent'), ('decimals', 2), ('custom.width', 110), ('custom.cellOptions', {'type': 'color-text'}),
                                  ('color', {'mode': 'thresholds'}), ('thresholds', steps((None, 'red'), (99, 'orange'), (99.9, 'green')))]),
        ]
        if cert:
            overrides.append(field('Certificate', [('unit', 'suffix: days'), ('decimals', 0), ('custom.width', 110),
                                                   ('custom.cellOptions', {'type': 'color-text'}), ('color', {'mode': 'thresholds'}),
                                                   ('thresholds', steps((None, 'red'), (7, 'orange'), (14, 'green')))]))
        p = {'id': len(self.panels) + 1, 'type': 'table', 'title': title, 'datasource': DS, 'targets': targets,
             'gridPos': self._place(24, h),
             'transformations': [
                 {'id': 'timeSeriesTable', 'options': {'A': {'stat': 'lastNotNull', 'timeField': 'Time'},
                                                       'B': {'stat': 'lastNotNull', 'timeField': 'Time'}}},
                 {'id': 'merge', 'options': {}},
                 {'id': 'organize', 'options': {'excludeByName': {'Time': True},
                                                'renameByName': rename,
                                                'indexByName': {src[n]: i for i, n in enumerate(order)}}},
                 {'id': 'sortBy', 'options': {'sort': [{'field': 'Endpoint'}]}},
             ],
             'fieldConfig': {'defaults': {'custom': {'align': 'auto', 'cellOptions': {'type': 'auto'}, 'inspect': False},
                                          'thresholds': steps((None, 'green')), 'color': {'mode': 'thresholds'}},
                             'overrides': overrides},
             'options': {'showHeader': True, 'cellHeight': 'sm', 'footer': {'show': False}}}
        if desc:
            p['description'] = desc
        self.panels.append(p)

    def merge_table(self, title, key, columns, h=6, w=24, desc=None):
        """One row per value of `key`, one column per instant query: columns = [(header, expr, props), ...]."""
        targets, rename, order, overrides = [], {key: key.capitalize()}, {key: 0}, []
        for i, (header, expr, props) in enumerate(columns):
            ref = chr(65 + i)
            targets.append({'refId': ref, 'datasource': self.ds, 'expr': expr, 'legendFormat': '__auto',
                            'range': False, 'instant': True, 'format': 'table',
                            **({'queryType': 'instant'} if self.ds['type'] == 'loki' else {})})
            rename['Value #' + ref] = header
            order['Value #' + ref] = i + 1
            overrides.append({'matcher': {'id': 'byName', 'options': header}, 'properties': [{'id': k, 'value': v} for k, v in props]})
        p = {'id': len(self.panels) + 1, 'type': 'table', 'title': title, 'datasource': self.ds, 'targets': targets,
             'gridPos': self._place(w, h),
             'transformations': [{'id': 'merge', 'options': {}},
                                 {'id': 'organize', 'options': {'excludeByName': {'Time': True}, 'renameByName': rename, 'indexByName': order}},
                                 {'id': 'sortBy', 'options': {'sort': [{'field': key.capitalize()}]}}],
             'fieldConfig': {'defaults': {'custom': {'align': 'auto', 'cellOptions': {'type': 'auto'}, 'inspect': False},
                                          'thresholds': {'mode': 'absolute', 'steps': [{'color': 'green', 'value': None}]},
                                          'color': {'mode': 'thresholds'}},
                             'overrides': overrides},
             'options': {'showHeader': True, 'cellHeight': 'sm', 'footer': {'show': False}}}
        if desc:
            p['description'] = desc
        self.panels.append(p)

    def stat(self, title, expr, **kw):
        kw.setdefault('w', 4)
        kw.setdefault('h', 4)
        self.panel('stat', title, expr, **kw)

    def graph(self, title, exprs, **kw):
        self.panel('timeseries', title, exprs, **kw)

    def sql(self, kind, title, query, w=4, h=4, desc=None, series=False, options=None, defaults=None,
            overrides=None):
        """A panel fed by one SQL query (Postgres data source). `options` and `defaults` extend the panel's own."""
        target = {'refId': 'A', 'datasource': self.ds, 'rawSql': ' '.join(query.split()), 'rawQuery': True,
                  'editorMode': 'code', 'format': 'time_series' if series else 'table'}
        d = {'thresholds': {'mode': 'absolute', 'steps': [{'color': 'blue', 'value': None}]},
             'color': {'mode': 'fixed', 'fixedColor': 'blue'}}
        if kind == 'stat':
            d['decimals'] = 0
            opts = {'reduceOptions': {'calcs': ['lastNotNull'], 'fields': '', 'values': False},
                    'colorMode': 'value', 'graphMode': 'area' if series else 'none',
                    'textMode': 'value' if series else 'value_and_name', 'justifyMode': 'center',
                    'orientation': 'vertical', 'wideLayout': True}
        elif kind == 'timeseries':
            d['custom'] = {'drawStyle': 'bars', 'fillOpacity': 70, 'lineWidth': 0, 'showPoints': 'never'}
            d['decimals'], d['min'] = 0, 0
            opts = {'legend': {'showLegend': False}, 'tooltip': {'mode': 'single'}}
        elif kind == 'bargauge':
            d['decimals'], d['min'] = 0, 0
            opts = {'reduceOptions': {'calcs': ['lastNotNull'], 'fields': '', 'values': False}, 'displayMode': 'basic',
                    'orientation': 'horizontal', 'showUnfilled': True, 'valueMode': 'color', 'namePlacement': 'left',
                    'sizing': 'auto', 'minVizHeight': 24}
        elif kind == 'piechart':
            d['color'] = {'mode': 'palette-classic'}
            opts = {'reduceOptions': {'calcs': ['lastNotNull'], 'fields': '', 'values': False}, 'pieType': 'donut',
                    'displayLabels': [], 'tooltip': {'mode': 'single'},
                    'legend': {'displayMode': 'table', 'placement': 'right', 'showLegend': True, 'values': ['value']}}
        else:
            d['color'] = {'mode': 'thresholds'}
            d['thresholds']['steps'][0]['color'] = 'text'
            d['custom'] = {'align': 'auto', 'cellOptions': {'type': 'auto'}, 'filterable': False}
            opts = {'showHeader': True, 'cellHeight': 'md', 'footer': {'show': False}}
        d.update(defaults or {})
        opts.update(options or {})
        p = {'id': len(self.panels) + 1, 'type': kind, 'title': title, 'datasource': self.ds, 'targets': [target],
             'gridPos': self._place(w, h), 'fieldConfig': {'defaults': d, 'overrides': overrides or []},
             'options': opts}
        if desc:
            p['description'] = desc
        self.panels.append(p)

    def note(self, text, h=2):
        """A line of plain words across the top."""
        self.panels.append({'id': len(self.panels) + 1, 'type': 'text', 'title': '', 'transparent': True,
                            'gridPos': self._place(24, h), 'options': {'mode': 'markdown', 'content': text}})

    def write(self):
        dash = {'uid': self.uid, 'title': self.title, 'description': self.description, 'tags': [self.tag],
                'timezone': 'browser', 'schemaVersion': 41, 'version': 1, 'refresh': self.refresh, 'editable': False,
                'graphTooltip': 1, 'time': {'from': self.time, 'to': 'now'}, 'panels': self.panels,
                'templating': {'list': list(self.variables)}, 'annotations': {'list': list(self.annotations)},
                'links': [{'type': 'dashboards', 'tags': [t], 'asDropdown': True,
                           'title': {'returnit': 'ReturnIt'}.get(t, t.capitalize()) + ' dashboards',
                           'includeVars': False, 'keepTime': True, 'targetBlank': False, 'icon': 'external link'}
                          for t in (self.tag, *self.also)]}
        os.makedirs(self.out, exist_ok=True)
        with open(os.path.join(self.out, self.uid + '.json'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps(dash, indent=2) + '\n')
        print(f'{self.uid}.json: {len(self.panels)} panels')


CPU = '100 * (1 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m])))'
MEM = '100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)'
DISK = '100 * (1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})'
REQ = f'caddy_http_request_duration_seconds_count{{{CADDY}}}'
ERR5 = f'100 * sum(rate(caddy_http_request_duration_seconds_count{{{CADDY},code=~"5.."}}[5m])) / clamp_min(sum(rate({REQ}[5m])), 1e-9)'
FAILING = 'sum(returnit_object_deletions_failing) + sum(returnit_account_emails_failing) + sum(returnit_identity_deletions_failing)'

# 1. Overview: the page support opens first
b = Board('returnit-overview', 'ReturnIt overview',
          'Is ReturnIt up, is it fast, is background work flowing. Open this first; the other dashboards go deeper.')
b.row('Is it up?')
b.stat('Public services', 'probe_success{job=~"blackbox-(http|redirect|apk)",name!="API (internal)"}', w=12, h=5,
       legend='{{name}}', mappings=UPDOWN, base='red', thresholds=[(1, 'green')])
b.stat('Uptime 24 h (public)', 'avg(avg_over_time(probe_success{job=~"blackbox-(http|redirect|apk)",name!="API (internal)"}[24h])) * 100',
       w=4, h=5, unit='percent', decimals=2, base='red', thresholds=[(99, 'orange'), (99.9, 'green')])
b.stat('Server errors (5xx)', ERR5, w=4, h=5, unit='percent', decimals=2, thresholds=[(1, 'orange'), (5, 'red')],
       desc='Share of requests answered with a 5xx code over the last 5 minutes.')
b.stat('Reminders overdue', 'returnit_notifications_overdue', w=4, h=5, thresholds=[(1, 'red')],
       desc='Reminders due more than 5 minutes ago and still unsent.')
b.row('Health')
b.stat('Failing background jobs', FAILING, w=8, thresholds=[(1, 'red')])
b.stat('Tasks given up', 'sum(returnit_queue_tasks{state="archived"})', w=8, thresholds=[(1, 'orange')])
b.stat('Unhealthy containers', f'count(returnit_container_healthy{{{APP}}} == 0) or vector(0)', w=8, thresholds=[(1, 'red')], decimals=0)
b.row('Speed and traffic')
b.graph('Response time (public, end to end)', 'probe_duration_seconds{job=~"blackbox-(http|redirect|apk)",name!="API (internal)"}',
        unit='s', legend='{{name}}')
b.graph('Requests per second by site', f'sum by (server) (rate({REQ}[5m]))', unit='reqps', legend='{{server}}')
b.graph('Responses by status class', [f'sum(rate({REQ}[5m])) by (code)'], unit='reqps', legend='{{code}}', stack=True)
b.graph('Queue tasks by state', 'sum by (state) (returnit_queue_tasks)', legend='{{state}}')
b.row('Collectors')
b.stat('Scrape targets', 'up', w=24, h=4, legend='{{job}}', mappings=UPDOWN, base='red', thresholds=[(1, 'green')],
       desc='Every source Prometheus reads. DOWN means its numbers are missing from these dashboards.')
b.write()

# 2 and 3. Server: the laptop both products run on (folder "Server"): the machine first, then every container
b = Board('server', 'Server', 'The home server, shared by ReturnIt and Fome: CPU, memory, disk, network, temperature, battery and every container.')
b.tag, b.out = 'server', OUT + '-server'
b.row('Now')
b.stat('CPU', CPU, w=3, unit='percent', thresholds=[(70, 'orange'), (90, 'red')])
b.stat('Memory', MEM, w=3, unit='percent', thresholds=[(80, 'orange'), (92, 'red')])
b.stat('Disk /', DISK, w=3, unit='percent', thresholds=[(80, 'orange'), (90, 'red')])
b.stat('Load (1 min)', 'node_load1', w=3, thresholds=[(2, 'orange'), (4, 'red')], desc='2 cores: above 2 the CPU is saturated.')
b.stat('CPU temperature', 'max(node_hwmon_temp_celsius{chip=~".*coretemp.*"})', w=3, unit='celsius', thresholds=[(75, 'orange'), (90, 'red')])
b.stat('Battery', 'node_power_supply_capacity{power_supply="BAT0"}', w=3, unit='percent', base='red', thresholds=[(30, 'orange'), (60, 'green')])
b.stat('On mains power', 'node_power_supply_online{power_supply="AC0"}', w=3, base='red', thresholds=[(1, 'green')],
       mappings=[{'type': 'value', 'options': {'0': {'text': 'ON BATTERY', 'color': 'red', 'index': 0}, '1': {'text': 'YES', 'color': 'green', 'index': 1}}}])
b.stat('Up since', 'time() - node_boot_time_seconds', w=3, unit='dtdurations')
b.row('CPU and memory')
b.graph('CPU use', [CPU, '100 * avg(rate(node_cpu_seconds_total{mode="iowait"}[5m]))'], unit='percent', legend=['used', 'waiting for disk'], maxv=100, minv=0)
b.graph('Memory', ['node_memory_MemTotal_bytes - node_memory_MemAvailable_bytes', 'node_memory_MemTotal_bytes',
                   'node_memory_SwapTotal_bytes - node_memory_SwapFree_bytes'], unit='bytes', legend=['used', 'total', 'swap used'])
b.graph('Load average', ['node_load1', 'node_load5', 'node_load15'], legend=['1 min', '5 min', '15 min'])
b.graph('OOM kills', 'increase(node_vmstat_oom_kill[1h])', legend='per hour', decimals=0,
        desc='The kernel killed a process for lack of memory. See the containers below for which one.')
b.row('Disk')
b.graph('Disk use /', DISK, unit='percent', legend='/', minv=0, maxv=100)
b.graph('Disk throughput', ['sum(rate(node_disk_read_bytes_total{device=~"sd.*|nvme.*"}[5m]))', 'sum(rate(node_disk_written_bytes_total{device=~"sd.*|nvme.*"}[5m]))'],
        unit='Bps', legend=['read', 'write'])
b.row('Network')
b.graph('Traffic per interface (in)', 'rate(node_network_receive_bytes_total{device=~"wl.*|en.*|tailscale.*"}[5m])', unit='Bps', legend='{{device}}')
b.graph('Traffic per interface (out)', 'rate(node_network_transmit_bytes_total{device=~"wl.*|en.*|tailscale.*"}[5m])', unit='Bps', legend='{{device}}')
b.graph('Network errors and drops', ['sum by (device) (rate(node_network_receive_errs_total{device=~"wl.*|en.*"}[5m]) + rate(node_network_transmit_errs_total{device=~"wl.*|en.*"}[5m]))',
                                     'sum by (device) (rate(node_network_receive_drop_total{device=~"wl.*|en.*"}[5m]) + rate(node_network_transmit_drop_total{device=~"wl.*|en.*"}[5m]))'],
        unit='pps', legend=['errors {{device}}', 'drops {{device}}'])
b.graph('Ping: router and internet', 'probe_icmp_duration_seconds{phase="rtt"}', unit='s', legend='{{name}}',
        desc='A slow or failing router ping points at the Wi-Fi; a slow internet ping with a fast router points at the ISP.')
b.row('Temperature and power')
b.graph('Temperatures', 'node_hwmon_temp_celsius{chip!~".*asus.*"} > -50 < 150', unit='celsius', legend='{{chip}} {{sensor}}',
        desc='The ASUS WMI sensor and an unused thermal zone report impossible values and are left out.')
b.graph('Battery and mains', ['node_power_supply_capacity{power_supply="BAT0"}', '100 * node_power_supply_online{power_supply="AC0"}'],
        unit='percent', legend=['battery %', 'mains (100 = on)'], minv=0, maxv=100)
b.row('Containers (ReturnIt and Fome)')
b.stat('OOM kills (24 h)', f'sum(increase(container_oom_events_total{{{CG}}}[24h])) + sum(returnit_container_oom_killed{{{ALL}}})', w=4,
       thresholds=[(1, 'red')], decimals=0, desc='Kernel OOM events in container cgroups, plus containers whose last exit was an OOM kill.')
b.stat('Restarts by Docker', f'sum(returnit_container_restart_count{{{ALL}}})', w=4, thresholds=[(1, 'orange'), (5, 'red')], decimals=0,
       desc='Restarts done by the restart policy since each container was created (a crash loop shows up here).')
b.stat('Unhealthy', f'count(returnit_container_healthy{{{ALL}}} == 0) or vector(0)', w=4, thresholds=[(1, 'red')], decimals=0)
b.stat('Running', f'sum(returnit_container_running{{{ALL}}})', w=4)
b.stat('Stopped', f'count(returnit_container_running{{{ALL},name!~".*migrate.*"}} == 0) or vector(0)', w=4, thresholds=[(1, 'orange')], decimals=0,
       desc='Containers that exist but are not running (the one-off migrate job is left out).')
b.stat('Memory of all containers', 'sum(' + named(f'container_memory_working_set_bytes{{{CG}}}') + ')', w=4, unit='bytes')
b.stat('Health checks', f'returnit_container_healthy{{{ALL}}}', w=24, h=4, legend='{{name}}', base='red', thresholds=[(1, 'green')],
       mappings=[{'type': 'value', 'options': {'0': {'text': 'UNHEALTHY', 'color': 'red', 'index': 0}, '1': {'text': 'HEALTHY', 'color': 'green', 'index': 1}}}])
b.row('Per container')
b.graph('CPU (1.0 = one full core)', 'sum by (name) (' + named(f'rate(container_cpu_usage_seconds_total{{{CG}}}[5m])') + ')', unit='percentunit', legend='{{name}}')
b.graph('Memory', named(f'container_memory_working_set_bytes{{{CG}}}'), unit='bytes', legend='{{name}}')
b.panel('bargauge', 'Memory against limit (limited containers)',
        '100 * ' + named(f'container_memory_working_set_bytes{{{CG}}}') + ' / ' + named(f'(container_spec_memory_limit_bytes{{{CG}}} > 0 < 1e15)'),
        w=12, h=8, unit='percent', minv=0, maxv=100, legend='{{name}}', thresholds=[(80, 'orange'), (95, 'red')])
b.graph('OOM events per container', named(f'increase(container_oom_events_total{{{CG}}}[1h])'), legend='{{name}}', decimals=0)
b.graph('Restarts by Docker', f'returnit_container_restart_count{{{ALL}}}', legend='{{name}}', decimals=0)
b.graph('Running for', named(f'time() - container_start_time_seconds{{{CG}}}'), unit='s', legend='{{name}}')
b.write()

# 4. Traffic through Caddy
b = Board('returnit-traffic', 'ReturnIt traffic', 'Requests through Caddy per site (api, auth, dl, files, monitor): volume, status codes, latency.')
b.row('Now')
b.stat('Requests per second', f'sum(rate({REQ}[5m]))', w=6, unit='reqps')
b.stat('Server errors (5xx)', ERR5, w=6, unit='percent', decimals=2, thresholds=[(1, 'orange'), (5, 'red')])
b.stat('Client errors (4xx)', f'100 * sum(rate(caddy_http_request_duration_seconds_count{{{CADDY},code=~"4.."}}[5m])) / clamp_min(sum(rate({REQ}[5m])), 1e-9)',
       w=6, unit='percent', decimals=1, thresholds=[(10, 'orange'), (25, 'red')], desc='Many 401/404 can mean a broken app version or someone probing.')
b.stat('In flight', 'sum(caddy_http_requests_in_flight)', w=6)
b.row('Per site')
b.graph('Requests per second', f'sum by (server) (rate({REQ}[5m]))', unit='reqps', legend='{{server}}')
b.graph('Status codes', f'sum by (code) (rate({REQ}[5m]))', unit='reqps', legend='{{code}}', stack=True)
b.graph('Latency p50', f'histogram_quantile(0.5, sum by (le, server) (rate(caddy_http_request_duration_seconds_bucket{{{CADDY}}}[5m])))', unit='s', legend='{{server}}')
b.graph('Latency p95', f'histogram_quantile(0.95, sum by (le, server) (rate(caddy_http_request_duration_seconds_bucket{{{CADDY}}}[5m])))', unit='s', legend='{{server}}')
b.graph('5xx per site', f'sum by (server) (rate(caddy_http_request_duration_seconds_count{{{CADDY},code=~"5.."}}[5m]))', unit='reqps', legend='{{server}}')
b.graph('Bytes sent per site', f'sum by (server) (rate(caddy_http_response_size_bytes_sum{{{CADDY}}}[5m]))', unit='Bps', legend='{{server}}')
b.write()

# 5. Uptime (blackbox): one table per group, like a status page
PUB = 'job=~"blackbox-(http|redirect|apk)",name!="API (internal)"'
INT = 'name=~"API \\\\(internal\\\\)|Postgres|Redis|MinIO|Keycloak"'
NET = 'job="blackbox-icmp"'
b = Board('returnit-uptime', 'ReturnIt uptime', 'Probes from the server every minute: public sites through Cloudflare, internal services, router, internet.')
b.stat('Endpoints failing', 'count(probe_success{job!="blackbox-fome"} == 0) or vector(0)', w=6, h=5, thresholds=[(1, 'red')], decimals=0)
b.stat('Endpoints slow (> 3 s)', 'count(probe_duration_seconds{job!="blackbox-fome"} > 3) or vector(0)', w=6, h=5, thresholds=[(1, 'orange')], decimals=0)
b.stat('Certificates ending < 14 days', 'count((probe_ssl_earliest_cert_expiry{job!="blackbox-fome"} - time()) / 86400 < 14) or vector(0)', w=6, h=5,
       thresholds=[(1, 'orange')], decimals=0, desc='Cloudflare renews the edge certificates by itself; this only warns if it does not.')
b.panel('stat', 'Endpoints up / watched', ['sum(probe_success{job!="blackbox-fome"})', 'count(probe_success{job!="blackbox-fome"})'], w=6, h=5, legend=['up', 'watched'], decimals=0)
b.probe_table('Public (through Cloudflare, as users reach it)', PUB, h=8)
b.probe_table('Internal services (on the server, no Cloudflare)', INT, h=7, cert=False)
b.probe_table('Network (Wi-Fi to the router, and the internet)', NET, h=4, cert=False,
              desc='A failing router ping points at the Wi-Fi; a failing internet ping with a working router points at the ISP.')
b.row('Details')
b.graph('Response time per endpoint', [f'probe_duration_seconds{{{PUB}}}', f'probe_duration_seconds{{{INT}}}'], w=24, h=10, unit='s',
        legend=['{{name}}', '{{name}}'], legend_table=['mean', 'max', 'lastNotNull'],
        desc='Public endpoints go through Cloudflare and back (colours); internal services are probed on the server (blue).',
        overrides=[{'matcher': {'id': 'byFrameRefID', 'options': 'B'},
                    'properties': [{'id': 'color', 'value': {'mode': 'fixed', 'fixedColor': 'blue'}}]}])
b.panel('bargauge', 'Certificate days left', f'max by (name) ((probe_ssl_earliest_cert_expiry{{{PUB}}} - time()) / 86400)', w=24, h=7,
        unit='suffix: days', decimals=0, minv=0, maxv=90, legend='{{name}}', bars='basic', base='red', thresholds=[(7, 'orange'), (14, 'green')],
        desc='Edge certificates of Cloudflare, renewed by Cloudflare. Orange below 14 days, red below 7.')
b.graph('Ping', 'probe_icmp_duration_seconds{phase="rtt"}', unit='s', legend='{{name}}', legend_table=['mean', 'max', 'lastNotNull'])
b.graph('DNS lookup', f'probe_dns_lookup_time_seconds{{{PUB}}}', unit='s', legend='{{name}}', legend_table=['mean', 'max', 'lastNotNull'])
b.graph('HTTP status returned', f'probe_http_status_code{{{PUB}}}', w=24, h=6, legend='{{name}}', decimals=0)
b.write()

# 6. Data stores
b = Board('returnit-data', 'ReturnIt data stores', 'Postgres, Redis and MinIO (receipt files).')
b.row('Postgres')
b.stat('Postgres', 'pg_up', w=4, mappings=UPDOWN, base='red', thresholds=[(1, 'green')])
b.stat('Database size', 'pg_database_size_bytes{datname="returnit"}', w=5, unit='bytes')
b.stat('Connections', 'sum(pg_stat_activity_count{datname="returnit"})', w=5)
b.stat('Max connections', 'pg_settings_max_connections', w=5)
b.stat('Deadlocks (24 h)', 'increase(pg_stat_database_deadlocks{datname="returnit"}[24h])', w=5, thresholds=[(1, 'orange')], decimals=0)
b.graph('Transactions per second', ['rate(pg_stat_database_xact_commit{datname="returnit"}[5m])', 'rate(pg_stat_database_xact_rollback{datname="returnit"}[5m])'],
        unit='ops', legend=['commit', 'rollback'])
b.graph('Connections by state', 'sum by (state) (pg_stat_activity_count{datname="returnit"})', legend='{{state}}', stack=True)
b.graph('Cache hit ratio', 'rate(pg_stat_database_blks_hit{datname="returnit"}[5m]) / clamp_min(rate(pg_stat_database_blks_hit{datname="returnit"}[5m]) + rate(pg_stat_database_blks_read{datname="returnit"}[5m]), 1e-9)',
        unit='percentunit', legend='hit ratio', minv=0, maxv=1)
b.graph('Rows changed per second', ['rate(pg_stat_database_tup_inserted{datname="returnit"}[5m])', 'rate(pg_stat_database_tup_updated{datname="returnit"}[5m])',
                                    'rate(pg_stat_database_tup_deleted{datname="returnit"}[5m])'], unit='ops', legend=['inserted', 'updated', 'deleted'])
b.row('Redis (queues and cache)')
b.stat('Redis', 'redis_up', w=4, mappings=UPDOWN, base='red', thresholds=[(1, 'green')])
b.stat('Memory', 'redis_memory_used_bytes', w=5, unit='bytes')
b.stat('Clients', 'redis_connected_clients', w=5)
b.stat('Keys', 'sum(redis_db_keys)', w=5)
b.stat('Evicted keys (24 h)', 'increase(redis_evicted_keys_total[24h])', w=5, thresholds=[(1, 'orange')], decimals=0)
b.graph('Commands per second', 'rate(redis_commands_processed_total[5m])', unit='ops', legend='commands')
b.graph('Memory', 'redis_memory_used_bytes', unit='bytes', legend='used')
b.merge_table('Task queues (asynq)', 'queue', [
    ('Pending', 'sum by (queue) (returnit_queue_tasks{state="pending"})', []),
    ('Active', 'sum by (queue) (returnit_queue_tasks{state="active"})', []),
    ('Retry', 'sum by (queue) (returnit_queue_tasks{state="retry"})', WARN_RETRY),
    ('Given up', 'sum by (queue) (returnit_queue_tasks{state="archived"})', WARN_ARCHIVED),
    ('Oldest waiting', 'max by (queue) (returnit_queue_latency_seconds)', [('unit', 's')] + WARN_LATENCY),
], w=24, h=5, desc='Every Redis key belongs to these queues. default: reminders, e-mails, file deletions; push: phone notifications. Given up = failed after every retry.')
b.row('MinIO (receipt files)')
b.stat('Stored', 'max(minio_cluster_usage_total_bytes)', w=8, unit='bytes')
b.stat('Files', 'max(minio_cluster_usage_object_total)', w=8)
b.stat('Free space', 'max(minio_cluster_capacity_usable_free_bytes)', w=8, unit='bytes')
b.graph('Stored per bucket', 'minio_bucket_usage_total_bytes', unit='bytes', legend='{{bucket}}')
b.graph('Files per bucket', 'minio_bucket_usage_object_total', legend='{{bucket}}', decimals=0)
b.write()

# 7 and 8. Fome, the other app on this machine (folder "Fome"): an overview, and a log explorer to dig in.
LOKI = {'type': 'loki', 'uid': 'loki'}
APPLOG = '{project="fome", service="app"}'
REQLOG = APPLOG + ' | json | msg="request" | route!="GET /health"'
DURATION = REQLOG + ' | unwrap duration_ms | __error__=""'
# app logs JSON, the backup logs level=..., cloudflared logs ERR/WRN: levels and failures are matched on the line
TROUBLE = r'"status":[45][0-9]{2}|"level":"(WARN|ERROR)"|level=(warn|error|fatal)| (WRN|ERR|FTL) '
# parse what is JSON, keep the rest
PARSE = ' | json | drop __error__, __error_details__'
SHORT = (' | line_format `{{ if .route }}{{ .status }}  {{ .route }}  {{ .duration_ms }} ms  id={{ .request_id }}'
         '{{ if .error_type }}  {{ .error_type }} {{ .pg_code }} {{ .pg_table }} {{ .pg_constraint }}{{ end }}'
         '{{ else }}{{ __line__ }}{{ end }}`')
PROBE = 'job="blackbox-fome"'


def count(selector, window='$__range'):
    return f'sum(count_over_time({selector} [{window}])) or vector(0)'


b = Board('fome-overview', 'Fome', 'Is Fome up, backed up and fast, and what is failing. Container CPU and memory are in the Server '
          'dashboard; the log lines in the Fome log explorer (both linked top right).')
b.tag, b.out, b.also = 'fome', OUT + '-fome', ('server',)
b.annotations = [{'name': 'App started', 'datasource': LOKI, 'enable': True, 'iconColor': 'purple',
                  'expr': APPLOG + ' |= "server mulai"', 'titleFormat': 'Fome app started (deploy or restart)'}]
API = 'job="blackbox-fome",name="Fome API"'
SITE = 'name=~"Fome site.*"'
OK_DOWN = [(1, 'green')]
b.stat('API', f'probe_success{{{API}}}', w=4, instant=True, mappings=UPDOWN, base='red', thresholds=OK_DOWN)
b.stat('Website', f'min(probe_success{{{SITE}}})', w=4, instant=True, mappings=UPDOWN, base='red', thresholds=OK_DOWN,
       desc='fome.site, both languages. DOWN when either page fails.')
b.ds = LOKI
b.stat('Backups, 26 h', 'sum(count_over_time({project="fome", service="backup"} |~ "snapshot [0-9a-f]+ saved" [26h])) or vector(0)',
       w=4, instant=True, decimals=0, base='red', thresholds=[(1, 'orange'), (2, 'green')],
       desc='Each night writes one snapshot on this laptop and one on Cloudflare R2: 2 is healthy.')
b.stat('Requests', count(REQLOG), w=4, instant=True, decimals=0, desc='In the selected time range, health checks not counted.')
b.stat('Answered without 5xx', f'100 - 100 * ({count(REQLOG + " | status>=500")}) / sum(count_over_time({REQLOG} [$__range]))', w=4,
       instant=True, unit='percent', decimals=2, base='red', thresholds=[(99, 'orange'), (99.9, 'green')])
b.stat('Response p95', f'quantile_over_time(0.95, {DURATION} [$__range]) by (service)', w=4, instant=True, unit='ms', decimals=0,
       thresholds=[(500, 'orange'), (2000, 'red')])
b.ds = DS
b.stat('API uptime, 7 days', f'avg_over_time(probe_success{{{API}}}[7d]) * 100', w=4, instant=True, unit='percent', decimals=2, base='red',
       thresholds=[(99, 'orange'), (99.9, 'green')])
b.stat('Certificates end in', f'min(probe_ssl_earliest_cert_expiry{{{PROBE}}} - time()) / 86400', w=4, instant=True, unit='suffix: days', decimals=0,
       base='red', thresholds=[(7, 'orange'), (14, 'green')])
b.ds = LOKI
b.stat('Server errors (5xx)', count(REQLOG + ' | status>=500'), w=4, instant=True, decimals=0, thresholds=[(1, 'red')])
b.stat('Refused (401, 403)', count(REQLOG + ' | status=~"401|403"'), w=4, instant=True, decimals=0, thresholds=[(20, 'orange'), (200, 'red')])
b.stat('Rate limited (429)', count(REQLOG + ' | status=429'), w=4, instant=True, decimals=0, thresholds=[(1, 'orange'), (50, 'red')])
b.stat('App starts', count(APPLOG + ' |= "server mulai"'), w=4, instant=True, decimals=0, base='blue',
       desc='Deploys and restarts in the selected time range; marked on the graphs too.')

b.row('Traffic and speed')
CLASSES = [('2', 'green'), ('3', 'blue'), ('4', 'orange'), ('5', 'red')]
b.graph('Requests by status', f'sum by (status) (count_over_time({REQLOG} [$__auto]))', legend='{{status}}', stack=True,
        overrides=[{'matcher': {'id': 'byRegexp', 'options': f'/^{c}[0-9]{{2}}$/'},
                    'properties': [{'id': 'color', 'value': {'mode': 'fixed', 'fixedColor': col}}]} for c, col in CLASSES])
b.graph('Response time (all routes)', [f'quantile_over_time({q}, {DURATION} [$__auto]) by (service)' for q in (0.5, 0.95, 0.99)],
        unit='ms', legend=['p50', 'p95', 'p99'])
b.panel('bargauge', 'Busiest routes', f'topk(10, sum by (route) (count_over_time({REQLOG} [$__range])))', h=10,
        legend='{{route}}', instant=True, bars='basic', minv=0, base='blue', decimals=0)
b.panel('bargauge', 'Slowest routes (p95)', f'topk(10, quantile_over_time(0.95, {DURATION} [$__range]) by (route))', h=10,
        unit='ms', legend='{{route}}', instant=True, bars='basic', minv=0, thresholds=[(500, 'orange'), (2000, 'red')])
ZERO = f'(sum by (route) (count_over_time({REQLOG} [$__range])) * 0)'
WARN = [('custom.cellOptions', {'type': 'color-text'}), ('color', {'mode': 'thresholds'})]


def cell(*steps):
    return WARN + [('thresholds', {'mode': 'absolute', 'steps': [{'color': c, 'value': v} for v, c in steps]})]


b.merge_table('Every route', 'route', [
    ('Requests', f'sum by (route) (count_over_time({REQLOG} [$__range]))', []),
    ('4xx', f'sum by (route) (count_over_time({REQLOG} | status>=400 | status<500 [$__range])) or {ZERO}', cell((None, 'text'), (1, 'orange'))),
    ('5xx', f'sum by (route) (count_over_time({REQLOG} | status>=500 [$__range])) or {ZERO}', cell((None, 'text'), (1, 'red'))),
    ('p95', f'quantile_over_time(0.95, {DURATION} [$__range]) by (route)', [('unit', 'ms'), ('decimals', 0)] + cell((None, 'text'), (500, 'orange'), (2000, 'red'))),
], h=12)
b.panels[-1]['transformations'][-1] = {'id': 'sortBy', 'options': {'sort': [{'field': 'Requests', 'desc': True}]}}

b.row('From outside')
b.ds = DS
b.graph('API response time by step', f'probe_http_duration_seconds{{{API}}}', unit='s', legend='{{phase}}', stack=True,
        desc='resolve = DNS, connect, tls, processing = waiting for Fome, transfer. Measured from this laptop through Cloudflare.')
b.panel('state-timeline', 'Up or down', f'probe_success{{{PROBE}}}', legend='{{name}}', mappings=UPDOWN, base='red', thresholds=OK_DOWN)
b.panels[-1]['fieldConfig']['defaults']['color'] = {'mode': 'thresholds'}
b.panels[-1]['options']['legend']['showLegend'] = False
b.panels[-1]['fieldConfig']['defaults']['custom'] = {'fillOpacity': 80, 'lineWidth': 0}

b.row('Backup and tunnel')
b.ds = LOKI
b.logs('Backup runs', '{project="fome", service="backup"} |~ `snapshot [0-9a-f]+ saved|job succeeded|job failed|level=error|gagal|Fatal`'
       ' | logfmt | drop __error__, __error_details__ | line_format `{{ if .msg }}{{ .msg }}{{ else }}{{ __line__ }}{{ end }}`', w=12, h=9)
TUNNEL = '{project="fome", service="cloudflared"}'
b.graph('Tunnel events', [f'sum(count_over_time({TUNNEL} |= "{x}" [$__auto]))' for x in (' ERR ', ' WRN ', 'Registered tunnel connection')],
        w=12, h=9, legend=['errors', 'warnings', 'connections opened'], stack=False)
b.panels[-1]['fieldConfig']['defaults']['custom'].update({'drawStyle': 'bars', 'fillOpacity': 70, 'lineWidth': 0})

b.row('Problems')
b.panel('bargauge', 'Server errors by cause',
        f'sum by (error_type, pg_code, pg_table) (count_over_time({REQLOG} | status>=500 [$__range]))', w=24, h=6,
        legend='{{error_type}} {{pg_code}} {{pg_table}}', instant=True, bars='basic', minv=0, base='red', decimals=0,
        desc='One bar per kind of failure.')
b.panels[-1]['fieldConfig']['defaults']['noValue'] = 'No server errors'
b.panels[-1]['fieldConfig']['defaults']['thresholds']['steps'][0]['color'] = 'green'
b.logs('Errors, warnings and refused requests', '{project="fome"} |~ `' + TROUBLE + '`' + PARSE + SHORT)
b.write()


def choice(name, label, pairs):
    """A dropdown with one choice: pairs of (text, value), the first one selected."""
    return {'type': 'custom', 'name': name, 'label': label, 'query': ','.join(f'{t} : {v}' for t, v in pairs),
            'current': {'text': pairs[0][0], 'value': pairs[0][1]},
            'options': [{'text': t, 'value': v, 'selected': i == 0} for i, (t, v) in enumerate(pairs)]}


def textbox(name, label):
    return {'type': 'textbox', 'name': name, 'label': label, 'query': '', 'current': {'text': '', 'value': ''},
            'options': [{'text': '', 'value': '', 'selected': True}]}


SERVICES = ['app', 'backup', 'cloudflared']
b = Board('fome-logs', 'Fome log explorer', 'Every Fome log line, with filters. Click a line to see all its fields. Kept 15 days.')
b.tag, b.out, b.ds = 'fome', OUT + '-fome', LOKI
b.variables = [
    {'type': 'custom', 'name': 'service', 'label': 'Service', 'query': ','.join(SERVICES), 'multi': True, 'includeAll': True,
     'allValue': '.+', 'current': {'text': ['All'], 'value': ['$__all']},
     'options': [{'text': 'All', 'value': '$__all', 'selected': True}] + [{'text': s, 'value': s, 'selected': False} for s in SERVICES]},
    choice('level', 'Level', [('All', '^'), ('Error', '"level":"ERROR"|level=(error|fatal)| (ERR|FTL) '),
                              ('Warning', '"level":"WARN"|level=warn| WRN ')]),
    choice('status', 'Status', [('All', '.*'), ('2xx', '2..'), ('4xx', '4..'), ('5xx', '5..')]),
    choice('health', 'Health checks', [('Hide', 'GET /health'), ('Show', 'none')]),
    textbox('route', 'Route contains'),
    textbox('request_id', 'Request ID'),
    textbox('search', 'Search text'),
]
PICKED = ('{project="fome", service=~"$service"} |~ `$level` |= `$request_id` |~ `(?i)$search`' + PARSE
          + ' | route!="$health" | status=~"$status" | route=~".*$route.*"')
b.graph('Lines over time', f'sum by (service) (count_over_time({PICKED} [$__auto]))', w=24, h=6, legend='{{service}}', stack=True)
b.panels[-1]['fieldConfig']['defaults']['custom'].update({'drawStyle': 'bars', 'fillOpacity': 70, 'lineWidth': 0})
b.logs('Log lines', PICKED + SHORT, h=22)
b.write()


# 9. Fome business: who the users are, who pays, and who needs a nudge (folder "Fome", in Indonesian). Reads the
# statistik views of Fome's database as the role keuangan_statistik: account and subscription data, nothing of anyone's
# finances.
FOMEDB = {'type': 'grafana-postgresql-datasource', 'uid': 'fome-db'}
ALLU = 'FROM statistik.pengguna'
PAID = "langganan IN ('premium', 'masa tenggang', 'dibatalkan')"
CUSTOMERS = "langganan NOT IN ('admin', 'uji')"
WIB = "AT TIME ZONE 'Asia/Jakarta'"
DAYS = "generate_series($__timeFrom()::timestamptz, $__timeTo()::timestamptz, interval '1 day') AS d"
GROWTH = f'SELECT d AS time, (SELECT count(*) {ALLU} WHERE daftar <= d) AS "Pengguna" FROM {DAYS}'
# one colour per subscription state, everywhere on this board
STATES = {'premium': 'green', 'coba gratis': 'blue', 'masa tenggang': 'yellow', 'dibatalkan': 'orange',
          'tertahan': 'orange', 'dijeda': 'orange', 'menunggu bayar': 'orange', 'berakhir': 'red', 'uji': 'purple',
          'gratis': 'transparent', 'admin': 'transparent'}


def field(name, *props):
    return {'matcher': {'id': 'byName', 'options': name}, 'properties': [{'id': k, 'value': v} for k, v in props]}


def paint(name, color):
    return field(name, ('color', {'mode': 'fixed', 'fixedColor': color}))


def status(column):
    return field(column, ('custom.cellOptions', {'type': 'color-background', 'mode': 'basic'}), ('custom.width', 130),
                 ('mappings', [{'type': 'value', 'options': {k: {'color': c, 'text': k, 'index': i}
                                                             for i, (k, c) in enumerate(STATES.items())}}]))


def date(column):
    return field(column, ('unit', 'time:DD MMM YYYY'), ('custom.width', 120))


def days(column, *steps, unit='hari'):
    return field(column, ('unit', 'suffix: ' + unit), ('decimals', 0), ('custom.width', 130),
                 ('mappings', [{'type': 'value', 'options': {'0': {'text': 'hari ini', 'index': 0}}}]),
                 ('custom.cellOptions', {'type': 'color-text'}), ('color', {'mode': 'thresholds'}),
                 ('thresholds', {'mode': 'absolute', 'steps': [{'color': c, 'value': v} for v, c in steps]}))


b = Board('fome-bisnis', 'Fome bisnis', 'Who uses Fome, who pays, who needs a nudge. Contains names and e-mail '
          'addresses: personal data.')
b.tag, b.out, b.ds, b.also = 'fome', OUT + '-fome', FOMEDB, ('server',)
b.time, b.refresh = 'now-90d', '5m'
b.note('Siapa yang memakai Fome, siapa yang membayar, dan siapa yang perlu disapa. Diperbarui tiap 5 menit. '
       'Ada **nama dan email** di sini, jadi jangan dibagikan. Pendapatan dalam rupiah ada di Play Console.')

b.sql('stat', 'Total pengguna', GROWTH, w=6, h=5, series=True, desc='Semua akun, termasuk admin dan akun uji. '
      'Garisnya menunjukkan pertumbuhan pada rentang waktu yang dipilih.')
b.sql('stat', 'Pengguna baru', f'''SELECT
      count(*) FILTER (WHERE daftar >= now() - interval '7 days') AS "7 hari ini",
      count(*) FILTER (WHERE daftar >= now() - interval '14 days' AND daftar < now() - interval '7 days')
      AS "7 hari sebelumnya" {ALLU}''', w=6, h=5, overrides=[paint('7 hari sebelumnya', '#8e8e8e')])
b.sql('stat', 'Aktif 7 hari terakhir', f'''SELECT
      count(*) FILTER (WHERE terakhir_aktif >= now() - interval '7 days') AS "Orang",
      100.0 * count(*) FILTER (WHERE terakhir_aktif >= now() - interval '7 days') / nullif(count(*), 0)
      AS "Dari semua pengguna" {ALLU}''', w=6, h=5, desc='Membuka app (ada permintaan ke server) dalam 7 hari.',
      defaults={'color': {'mode': 'fixed', 'fixedColor': 'green'}},
      overrides=[field('Dari semua pengguna', ('unit', 'percent'))])
b.sql('stat', 'Premium berbayar', f'''SELECT count(*) FILTER (WHERE {PAID}) AS "Orang",
      100.0 * count(*) FILTER (WHERE {PAID}) / nullif(count(*) FILTER (WHERE {CUSTOMERS}), 0) AS "Konversi" {ALLU}''',
      w=6, h=5, desc='Aktif, masa tenggang, atau sudah dibatalkan tetapi masa bayarnya belum habis. Konversi dihitung '
      'tanpa admin dan akun uji.', defaults={'color': {'mode': 'fixed', 'fixedColor': 'green'}},
      overrides=[field('Konversi', ('unit', 'percent'))])

b.sql('bargauge', 'Daftar, aktif, bayar', f'''SELECT count(*) AS "Daftar",
      count(*) FILTER (WHERE terakhir_aktif >= now() - interval '30 days') AS "Aktif 30 hari",
      count(*) FILTER (WHERE terakhir_aktif >= now() - interval '7 days') AS "Aktif 7 hari",
      count(*) FILTER (WHERE {PAID}) AS "Premium" {ALLU}''', w=8, h=8,
      options={'text': {'titleSize': 14, 'valueSize': 28}},
      overrides=[paint('Aktif 30 hari', 'semi-dark-blue'), paint('Aktif 7 hari', 'light-blue'), paint('Premium', 'green')])
b.sql('piechart', 'Status langganan', f'''SELECT count(*) FILTER (WHERE langganan = 'gratis') AS "Gratis",
      count(*) FILTER (WHERE langganan = 'coba gratis') AS "Coba gratis",
      count(*) FILTER (WHERE langganan IN ('premium', 'masa tenggang')) AS "Premium",
      count(*) FILTER (WHERE langganan = 'dibatalkan') AS "Dibatalkan",
      count(*) FILTER (WHERE langganan IN ('tertahan', 'dijeda', 'menunggu bayar')) AS "Bayar bermasalah",
      count(*) FILTER (WHERE langganan = 'berakhir') AS "Berakhir",
      count(*) FILTER (WHERE langganan IN ('uji', 'admin')) AS "Uji dan admin" {ALLU}''', w=8, h=8,
      overrides=[paint('Gratis', '#8e8e8e'), paint('Coba gratis', 'blue'), paint('Premium', 'green'),
                 paint('Dibatalkan', 'orange'), paint('Bayar bermasalah', 'yellow'), paint('Berakhir', 'red'),
                 paint('Uji dan admin', 'purple')])
b.sql('timeseries', 'Pertumbuhan pengguna', GROWTH, w=8, h=8, series=True, desc='Jumlah akun dari hari ke hari.',
      defaults={'custom': {'drawStyle': 'line', 'lineInterpolation': 'stepAfter', 'lineWidth': 2, 'fillOpacity': 20,
                           'showPoints': 'never'}})

b.row('Perlu perhatian')
b.sql('table', 'Coba gratis atau dibatalkan, habis dalam 14 hari', f'''SELECT email AS "Email", nama AS "Nama",
      langganan AS "Status", ceil(extract(epoch FROM berakhir - now()) / 86400) AS "Sisa" {ALLU}
      WHERE langganan IN ('coba gratis', 'dibatalkan', 'masa tenggang') AND berakhir < now() + interval '14 days'
      ORDER BY berakhir''', w=12, h=8, desc='Orang yang sebentar lagi kembali gratis.',
      defaults={'noValue': 'Belum ada yang akan habis'},
      overrides=[status('Status'), days('Sisa', (None, 'red'), (4, 'orange'), (8, 'text'))])
b.sql('table', 'Sudah 14 hari atau lebih tidak membuka app', f'''SELECT email AS "Email", nama AS "Nama",
      langganan AS "Status", floor(extract(epoch FROM now() - terakhir_aktif) / 86400) AS "Sudah" {ALLU}
      WHERE langganan <> 'admin' AND (terakhir_aktif IS NULL OR terakhir_aktif < now() - interval '14 days')
      ORDER BY terakhir_aktif NULLS FIRST LIMIT 100''', w=12, h=8,
      desc='Kandidat yang akan berhenti memakai. Kolom Sudah kosong berarti belum pernah membuka lagi.',
      defaults={'noValue': 'Semua masih rajin membuka'},
      overrides=[status('Status'), days('Sudah', (None, 'orange'), (31, 'red'))])

b.row('Aktivitas mencatat')
b.sql('timeseries', 'Transaksi dicatat per hari', f'''SELECT d AS time,
      coalesce((SELECT jumlah FROM statistik.transaksi_harian WHERE tanggal = (d {WIB})::date), 0) AS "Transaksi"
      FROM {DAYS}''', w=12, h=7, series=True, desc='Akun uji, saldo awal, dan yang sudah dihapus tidak dihitung.')
b.sql('stat', 'Total transaksi', f'''SELECT
      coalesce(sum(jumlah) FILTER (WHERE tanggal > (now() {WIB})::date - 7), 0) AS "7 hari ini",
      coalesce(sum(jumlah) FILTER (WHERE tanggal > (now() {WIB})::date - 14 AND tanggal <= (now() {WIB})::date - 7), 0)
      AS "7 hari sebelumnya" FROM statistik.transaksi_harian''', w=6, h=7,
      overrides=[paint('7 hari sebelumnya', '#8e8e8e')], options={'orientation': 'horizontal'})

b.sql('stat', 'Belum pernah mencatat', '''SELECT belum_mencatat AS "Orang",
      100.0 * belum_mencatat / nullif(terdaftar, 0) AS "Dari yang daftar" FROM statistik.aktivasi''', w=6, h=7,
      desc='Sudah daftar tetapi belum pernah mencatat satu transaksi pun. Tanpa admin dan akun uji. Di sinilah orang '
      'berhenti sebelum sempat memakai.', defaults={'color': {'mode': 'fixed', 'fixedColor': 'orange'}},
      overrides=[field('Dari yang daftar', ('unit', 'percent'))])

b.row('Semua pengguna')
b.sql('table', 'Daftar pengguna', f'''SELECT email AS "Email",
      concat(nama, CASE WHEN diblokir THEN ' (diblokir)' END) AS "Nama", langganan AS "Status",
      floor(extract(epoch FROM now() - terakhir_aktif) / 86400) AS "Terakhir aktif", daftar AS "Daftar",
      berakhir AS "Berakhir", mata_uang AS "Mata uang" {ALLU} ORDER BY daftar DESC LIMIT 1000''', w=24, h=12,
      desc='Klik judul kolom untuk mengurutkan. "Terakhir aktif 0 hari" berarti hari ini.',
      options={'footer': {'show': False}},
      defaults={'custom': {'align': 'auto', 'cellOptions': {'type': 'auto'}, 'filterable': True}},
      overrides=[status('Status'), days('Terakhir aktif', (None, 'green'), (8, 'orange'), (31, 'red'), unit='hari lalu'),
                 date('Daftar'), date('Berakhir'), field('Mata uang', ('custom.width', 100))])
b.write()
