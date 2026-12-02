import { useEffect, useState, type FormEvent } from 'react';
import { UserPlus } from 'lucide-react';
import { api } from '../../api/client';
import type { MemberItem } from '../../api/types';
import { roleLabels } from '../../app/navigation';

interface OrgMembersPageProps {
  onMembersChanged: () => void;
}

export default function OrgMembersPage({ onMembersChanged }: OrgMembersPageProps) {
  const [members, setMembers] = useState<MemberItem[]>([]);
  const [error, setError] = useState('');
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState('operator');
  const [saving, setSaving] = useState(false);

  const load = async () => {
    try {
      setError('');
      setMembers(await api.listMembers());
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载成员列表失败');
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
    try {
      await api.updateMemberStatus(item.membership_id, !item.is_active);
      await load();
      onMembersChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : '更新状态失败');
    }
  };

  return (
    <>
      <section className="card">
        <div className="section-head" style={{ marginBottom: 16 }}>
          <div>
            <h2>企业席位与成员管理（B 线）</h2>
            <p className="muted" style={{ margin: '4px 0 0' }}>
              停用离职员工后，其已有登录凭证会立即失效，历史操作保留在审计日志中。
            </p>
          </div>
          <span className="badge good">已实现 · PostgreSQL 持久化</span>
        </div>

        {error && (
          <div className="alert error" style={{ marginBottom: 14 }}>
            {error}
          </div>
        )}

        <table className="table">
          <thead>
            <tr>
              <th>姓名</th>
              <th>邮箱</th>
              <th>角色</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {members.map((m) => (
              <tr key={m.membership_id}>
                <td>{m.full_name}</td>
                <td>{m.email}</td>
                <td>{roleLabels[m.role] || m.role}</td>
                <td>
                  <span className={`badge ${m.is_active ? 'good' : 'warn'}`}>
                    {m.is_active ? '在职可用' : '已停用'}
                  </span>
                </td>
                <td>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => toggleStatus(m)}
                  >
                    {m.is_active ? '离职停用' : '重新启用'}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card">
        <h3 style={{ marginTop: 0 }}>新增企业子账号</h3>
        <form onSubmit={handleAdd} className="grid-2">
          <div className="field">
            <label>姓名</label>
            <input
              required
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              placeholder="例如：张合规"
            />
          </div>
          <div className="field">
            <label>企业邮箱</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="compliance@clinic.com"
            />
          </div>
          <div className="field">
            <label>初始密码（至少 8 位）</label>
            <input
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>
          <div className="field">
            <label>角色</label>
            <select value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="operator">GEO 运营</option>
              <option value="compliance_reviewer">医务/法务合规员</option>
              <option value="viewer">高管只读</option>
              <option value="org_admin">集团管理员</option>
            </select>
          </div>
          <div style={{ gridColumn: '1 / -1' }}>
            <button type="submit" className="btn primary" disabled={saving}>
              <UserPlus size={15} />
              {saving ? '创建中...' : '开通企业席位'}
            </button>
          </div>
        </form>
      </section>
    </>
  );
}
