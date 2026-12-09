import { useEffect, useState, type FormEvent } from 'react';
import { Plus, UserPlus } from 'lucide-react';
import { api } from '../../api/client';
import type { MemberItem } from '../../api/types';
import { roleLabels } from '../../app/navigation';
import { SideDrawer } from '../../shared/geoComponents';

interface OrgMembersPageProps {
  currentUserId: string;
  maxSeats: number;
  onMembersChanged: () => void;
}

export default function OrgMembersPage({ currentUserId, maxSeats, onMembersChanged }: OrgMembersPageProps) {
  const [members, setMembers] = useState<MemberItem[]>([]);
  const [error, setError] = useState('');
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState('operator');
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);
  const [roleFilter, setRoleFilter] = useState('');
  const [selectedId, setSelectedId] = useState('');
  const [confirmId, setConfirmId] = useState('');

  const load = async () => {
    try {
      setError('');
      setMembers(await api.listMembers());
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载成员列表失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleAdd = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError('');
    try {
      await api.createMember({ email, full_name: fullName, password, role });
      setEmail('');
      setFullName('');
      setPassword('');
      setAdding(false);
      await load();
      onMembersChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : '新增成员失败');
    } finally {
      setSaving(false);
    }
  };

  const toggleStatus = async (item: MemberItem) => {
    setError('');
    setConfirmId('');
    try {
      await api.updateMemberStatus(item.membership_id, !item.is_active);
      await load();
      onMembersChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : '更新状态失败');
    }
  };

  const active = members.filter((m) => m.is_active);
  const inactive = members.filter((m) => !m.is_active);
  const free = Math.max(0, maxSeats - active.length);
  const seatsFull = !loading && free === 0;
  const shownFree = Math.min(free, 24);
  const selected = members.find((m) => m.membership_id === selectedId) || active[0] || inactive[0];
  const roles = Array.from(new Set(active.map((m) => m.role)));

  const openAdd = () => {
    setError('');
    setAdding(true);
  };
  const pick = (id: string) => {
    setSelectedId(id);
    setConfirmId('');
  };

  return (
    <>
      {error && !adding && (
        <div className="alert error" role="alert">
          {error}
        </div>
      )}

      <div className="adm-room">
        <section className="card">
          <div className="adm-toolbar">
            <div>
              <h3>席位图</h3>
              <p className="muted">{loading ? '正在读取成员...' : `${active.length} 个在用，${free} 个空闲`}</p>
            </div>
            <button type="button" className="btn primary" disabled={seatsFull} onClick={openAdd}>
              <UserPlus size={16} />
              添加成员
            </button>
          </div>

          <div className="adm-chips" aria-label="按角色高亮">
            {['', ...roles].map((r) => (
              <button key={r || 'all'} type="button" aria-pressed={roleFilter === r} onClick={() => setRoleFilter(r)}>
                {r ? `${roleLabels[r] || r} ${active.filter((m) => m.role === r).length}` : '全部角色'}
              </button>
            ))}
          </div>

          {!loading && (
            <ul className="adm-seatmap">
              {active.map((m) => (
                <li key={m.membership_id}>
                  <button
                    type="button"
                    className={`seat ${m.role} ${roleFilter && roleFilter !== m.role ? 'dim' : ''}`}
                    aria-pressed={selected?.membership_id === m.membership_id}
                    onClick={() => pick(m.membership_id)}
                  >
                    <span aria-hidden>{m.full_name.slice(0, 1)}</span>
                    <small>{m.full_name}</small>
                  </button>
                </li>
              ))}
              {Array.from({ length: shownFree }, (_, i) => (
                <li key={`free-${i}`}>
                  <button type="button" className="seat free" onClick={openAdd} aria-label="空闲席位，添加成员">
                    <span aria-hidden>
                      <Plus size={18} />
                    </span>
                    <small>空闲</small>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {free > shownFree && <p className="muted">另有 {free - shownFree} 个空闲席位</p>}
          {seatsFull && <p className="muted">席位已用完。停用一个账号后才能添加新成员。</p>}

          {inactive.length > 0 && (
            <div className="adm-off">
              <b>已停用</b>
              {inactive.map((m) => (
                <button
                  key={m.membership_id}
                  type="button"
                  aria-pressed={selected?.membership_id === m.membership_id}
                  onClick={() => pick(m.membership_id)}
                >
                  {m.full_name}
                </button>
              ))}
            </div>
          )}
        </section>

        {selected && (
          <aside className="card adm-badge" aria-live="polite">
            <span className={`adm-avatar ${selected.role}`} aria-hidden>
              {selected.full_name.slice(0, 1)}
            </span>
            <h3>{selected.full_name}</h3>
            <p>{selected.email}</p>
            <dl>
              <dt>角色</dt>
              <dd>{roleLabels[selected.role] || selected.role}</dd>
              <dt>状态</dt>
              <dd>{selected.is_active ? '可用' : '已停用'}</dd>
            </dl>
            {selected.user_id === currentUserId ? (
              <p className="muted">这是你当前登录的账号</p>
            ) : confirmId === selected.membership_id ? (
              <div className="adm-confirm">
                <span>停用后立即无法登录</span>
                <button type="button" className="btn danger" onClick={() => toggleStatus(selected)}>
                  确认停用
                </button>
                <button type="button" className="btn" onClick={() => setConfirmId('')}>
                  取消
                </button>
              </div>
            ) : (
              <button
                type="button"
                className="btn"
                onClick={() => (selected.is_active ? setConfirmId(selected.membership_id) : toggleStatus(selected))}
              >
                {selected.is_active ? '停用账号' : '重新启用'}
              </button>
            )}
          </aside>
        )}
      </div>

      {adding && (
        <SideDrawer title="添加成员" subtitle="停用的账号历史操作仍保留在审计日志中" onClose={() => setAdding(false)}>
          {error && <div className="alert error">{error}</div>}
          <form onSubmit={handleAdd} className="adm-form">
            <div className="field">
              <label htmlFor="adm-name">姓名</label>
              <input id="adm-name" required value={fullName} onChange={(e) => setFullName(e.target.value)} placeholder="例如：张合规" />
            </div>
            <div className="field">
              <label htmlFor="adm-email">企业邮箱</label>
              <input id="adm-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="compliance@clinic.com" />
            </div>
            <div className="field">
              <label htmlFor="adm-pass">初始密码（至少 8 位）</label>
              <input id="adm-pass" type="password" autoComplete="new-password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="adm-role">角色</label>
              <select id="adm-role" value={role} onChange={(e) => setRole(e.target.value)}>
                <option value="operator">GEO 运营</option>
                <option value="compliance_reviewer">医务/法务合规员</option>
                <option value="viewer">高管只读</option>
                <option value="org_admin">集团管理员</option>
              </select>
            </div>
            <button type="submit" className="btn primary" disabled={saving}>
              {saving ? '创建中...' : '开通账号'}
            </button>
          </form>
        </SideDrawer>
      )}
    </>
  );
}
