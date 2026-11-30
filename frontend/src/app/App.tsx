import { useEffect, useState } from 'react';
import {
  BookOpenText,
  ChevronLeft,
  Flame,
  GraduationCap,
  Map,
  Target,
  UserRound,
} from 'lucide-react';

import { cn } from '../lib/cn';
import { getCurrentUser, setCurrentUser } from '../lib/currentUser';
import { getResumeContext } from '../lib/api/identity';
import { fetchLearningSession } from '../lib/api/learning';
import { handleFatalIdentityError } from '../lib/identityErrors';
import { sessionStateLabels } from '../lib/labels';
import type { CurrentUser, LearningSessionView, ResumeContext } from '../lib/types';
import { MaterialStudyPage } from '../pages/MaterialStudyPage';
import { PathNodeLearningPage } from '../pages/PathNodeLearningPage';
import { PathNodePracticePage } from '../pages/PathNodePracticePage';
import { PathPage } from '../pages/PathPage';
import { StartPage } from '../pages/StartPage';
import { UserProfilePage } from '../pages/UserProfilePage';
import type { Route } from './routes';
import { useHashRoute } from './useHashRoute';

type RenderRouteOptions = {
  currentUser: CurrentUser | null;
  learningSession: LearningSessionView | null;
  onIdentityEstablished: (user: CurrentUser, resumeContext: ResumeContext) => void;
  onSessionUpdated: (learningSession: LearningSessionView) => void;
  onSignOut: () => void;
};

const shellClass = 'h-screen w-screen overflow-hidden bg-white';
const appFrameClass = 'grid h-full w-full overflow-hidden lg:grid-cols-[auto_minmax(0,1fr)]';
const sidebarClass =
  'flex min-h-0 shrink-0 flex-col justify-between border-r border-slate-200 bg-white py-6 transition-all duration-300 ease-in-out max-lg:max-h-[260px] max-lg:w-full max-lg:overflow-auto lg:h-full';
const sidebarExpandedClass = 'px-4 lg:w-64';
const sidebarCollapsedClass = 'items-center px-3 lg:w-20';
const sidebarHeaderClass = 'flex items-center justify-between gap-3 border-b border-slate-100 pb-6';
const contentClass =
  'min-h-0 min-w-0 overflow-auto bg-white p-0 shadow-none';
const wideContentClass = 'max-w-none';
const eyebrowClass = 'm-0 mb-2 text-sm font-semibold text-text-muted';
const pageClass = 'grid gap-4';
const navLinkClass =
  'relative flex items-center gap-3 border border-transparent px-3 py-3 text-left transition-all duration-300 ease-in-out hover:border-slate-200 hover:bg-slate-50 hover:text-primary hover:shadow-sm';
const activeNavLinkClass =
  'border-slate-200 bg-indigo-50 text-primary shadow-sm shadow-indigo-100/50 before:absolute before:left-0 before:top-0 before:h-full before:w-1 before:bg-primary';
const navIconClass = 'h-5 w-5 shrink-0';
const navTextClass = 'grid min-w-0 gap-0.5';
const navTitleClass = 'text-sm font-bold leading-tight';
const navDescriptionClass = 'text-xs font-semibold leading-tight text-slate-500';

const sidebarTagMap: Record<string, string> = {
  submit_profiling: '去建档',
  submit_diagnosis: '去诊断',
  submit_code_lab: '去练习',
  review_mistake_analysis: '看解析',
  submit_node_feedback: '提交反馈',
  open_learning_node: '继续学习',
  continue_node_practice: '继续练习',
  review_practice_feedback: '查看反馈',
  open_next_node: '下一节点',
  demo_loop_completed: '已完成',
  path_completed: '已完成',
};

function renderRoute(
  route: Route,
  { currentUser, learningSession, onIdentityEstablished, onSessionUpdated, onSignOut }: RenderRouteOptions,
) {
  switch (route.name) {
    case 'path':
      return (
        <PathPage
          learningSession={learningSession}
          onSessionUpdated={onSessionUpdated}
          currentUser={currentUser}
        />
      );
    case 'pathNode':
      return (
        <PathNodeLearningPage
          learningSession={learningSession}
          nodeId={route.nodeId}
          onSessionUpdated={onSessionUpdated}
        />
      );
    case 'pathNodePractice':
      return (
        <PathNodePracticePage
          learningSession={learningSession}
          nodeId={route.nodeId}
          onSessionUpdated={onSessionUpdated}
        />
      );
    case 'user':
      return <UserProfilePage currentUser={currentUser} onSignOut={onSignOut} />;
    case 'materialStudy':
      if (!learningSession) {
        return <StartPage onIdentityEstablished={onIdentityEstablished} />;
      }
      return (
        <MaterialStudyPage
          studentId={learningSession.studentId}
          sessionId={learningSession.sessionId}
        />
      );
    case 'start':
    default:
      return <StartPage onIdentityEstablished={onIdentityEstablished} />;
  }
}

export function App() {
  const route = useHashRoute();
  const [learningSession, setLearningSession] =
    useState<LearningSessionView | null>(null);
  const [currentUser, setCurrentUserState] = useState<CurrentUser | null>(getCurrentUser);
  const [bootReady, setBootReady] = useState(false);
  const [isSidebarExpanded, setIsSidebarExpanded] = useState(true);
  const isWideWorkspaceRoute =
    route.name === 'path' || route.name === 'pathNode' || route.name === 'materialStudy';

  // Boot recovery: check local currentUser → GET resume-context
  useEffect(() => {
    const user = getCurrentUser();
    if (!user) {
      setBootReady(true);
      return;
    }

    let cancelled = false;
    getResumeContext(user.userId).then((result) => {
      if (cancelled) return;
      if (result.error) {
        // 404 USER_NOT_FOUND or 403 USER_IDENTITY_MISMATCH → clear local, back to start
        handleFatalIdentityError(() => setCurrentUserState(null));
        setBootReady(true);
        return;
      }
      if (result.data) {
        // Normalize userName from server
        setCurrentUser({ userId: result.data.user.id, userName: result.data.user.name });
        setCurrentUserState({ userId: result.data.user.id, userName: result.data.user.name });

        if (result.data.resumeContext.hasSession && result.data.resumeContext.sessionId) {
          fetchLearningSession(result.data.resumeContext.sessionId).then((sessionResult) => {
            if (cancelled) return;
            if (sessionResult.data) {
              setLearningSession(sessionResult.data);
              setBootReady(true);
            } else {
              // Session confirmed by resume-context but fetch failed —
              // clear identity so user can re-establish from start.
              handleFatalIdentityError(() => setCurrentUserState(null));
              setBootReady(true);
            }
          });
        } else {
          setBootReady(true);
        }
      }
    });

    return () => { cancelled = true; };
  }, []);

  // Redirect to path page when session exists but user is at start
  useEffect(() => {
    if (route.name === 'start' && learningSession && bootReady) {
      window.location.hash = '#/path';
    }
  }, [route.name, learningSession, bootReady]);

  function handleSignOut() {
    handleFatalIdentityError(() => {
      setCurrentUserState(null);
      setLearningSession(null);
    });
  }

  function handleIdentityEstablished(user: CurrentUser, resumeContext: ResumeContext) {
    setCurrentUser(user);
    setCurrentUserState(user);
    if (resumeContext.hasSession && resumeContext.sessionId) {
      fetchLearningSession(resumeContext.sessionId).then((result) => {
        if (result.data) {
          setLearningSession(result.data);
        } else {
          handleFatalIdentityError(() => setCurrentUserState(null));
        }
      });
    }
    window.location.hash = '#/path';
  }

  if (!bootReady) {
    return (
      <div className={shellClass}>
        <main className={contentClass}>
          <section className={pageClass}>
            <p className={eyebrowClass}>备考学习闭环</p>
            <p>载入中…</p>
          </section>
        </main>
      </div>
    );
  }

  if (route.name === 'start' && !learningSession) {
    return <StartPage onIdentityEstablished={handleIdentityEstablished} />;
  }

  return (
    <div className={shellClass}>
      <div className={appFrameClass}>
        <aside className={cn(sidebarClass, isSidebarExpanded ? sidebarExpandedClass : sidebarCollapsedClass)}>
          <div className="min-w-0">
            <div className={cn(sidebarHeaderClass, !isSidebarExpanded && 'justify-center')}>
              <div className={cn('flex min-w-0 items-center gap-3', !isSidebarExpanded && 'hidden')}>
                <div className="grid h-11 w-11 shrink-0 place-items-center border border-indigo-200 bg-indigo-600 text-white shadow-sm shadow-indigo-100">
                <GraduationCap aria-hidden="true" className="h-6 w-6" />
                </div>
                {isSidebarExpanded ? (
                  <div className="min-w-0">
                    <p className="m-0 text-xs font-semibold leading-tight text-slate-500">备考学习闭环</p>
                    <h1 className="m-0 truncate text-xl font-extrabold leading-tight text-slate-950">学习向导</h1>
                  </div>
                ) : null}
              </div>
              <button
                aria-expanded={isSidebarExpanded}
                aria-label={isSidebarExpanded ? '收起侧边栏' : '展开侧边栏'}
                className="grid h-9 w-9 shrink-0 place-items-center border border-slate-200 bg-white text-slate-400 shadow-sm transition-colors duration-fast hover:border-indigo-200 hover:text-primary"
                type="button"
                onClick={() => setIsSidebarExpanded((value) => !value)}
              >
                <ChevronLeft
                  aria-hidden="true"
                  className={cn('h-5 w-5 transition-transform duration-300', !isSidebarExpanded && 'rotate-180')}
                />
              </button>
            </div>

          {currentUser ? (
              <>
              <nav aria-label="主导航" className="mt-8 flex flex-wrap gap-2 lg:flex-col">
                {isSidebarExpanded ? (
                  <p className="m-0 w-full px-3 text-xs font-bold text-slate-400 lg:mb-3">核心闭环</p>
                ) : null}
                <a
                  aria-current={route.name === 'path' || route.name === 'pathNode' || route.name === 'pathNodePractice' ? 'page' : undefined}
                  className={cn(
                    navLinkClass,
                    !isSidebarExpanded && 'justify-center px-0',
                    (route.name === 'path' || route.name === 'pathNode' || route.name === 'pathNodePractice') && activeNavLinkClass,
                  )}
                  href="#/path"
                  title="路径页"
                >
                  <Map aria-hidden="true" className={navIconClass} />
                  {isSidebarExpanded ? (
                    <span className={navTextClass}>
                    <span className={navTitleClass}>路径页</span>
                    <span className={navDescriptionClass}>考点通关路径</span>
                    </span>
                  ) : null}
                </a>
                <a
                  aria-current={route.name === 'materialStudy' ? 'page' : undefined}
                  className={cn(
                    navLinkClass,
                    !isSidebarExpanded && 'justify-center px-0',
                    route.name === 'materialStudy' && activeNavLinkClass,
                  )}
                  href="#/material-study"
                  title="资料研读"
                >
                  <BookOpenText aria-hidden="true" className={navIconClass} />
                  {isSidebarExpanded ? (
                    <span className={navTextClass}>
                    <span className={navTitleClass}>资料研读</span>
                      <span className={navDescriptionClass}>认证学习资料</span>
                    </span>
                  ) : null}
                </a>
                <a
                  aria-current={route.name === 'user' ? 'page' : undefined}
                  className={cn(
                    navLinkClass,
                    !isSidebarExpanded && 'justify-center px-0',
                    route.name === 'user' && activeNavLinkClass,
                  )}
                  href="#/user"
                  title="用户页"
                >
                  <UserRound aria-hidden="true" className={navIconClass} />
                  {isSidebarExpanded ? (
                    <span className={navTextClass}>
                    <span className={navTitleClass}>用户页</span>
                    <span className={navDescriptionClass}>学习看板 & 错题本</span>
                    </span>
                  ) : null}
                </a>
              </nav>
              </>
            ) : null}
          </div>

          {currentUser && learningSession ? (
            <section
              className={cn(
                'border border-slate-200/80 bg-slate-50 shadow-sm transition-all duration-300 ease-in-out',
                isSidebarExpanded ? 'p-3.5' : 'grid justify-items-center gap-3 border-0 bg-transparent p-0 shadow-none',
              )}
              aria-label="学习状态"
            >
              {isSidebarExpanded ? <p className="m-0 mb-3 text-xs font-bold text-slate-400">学习状态</p> : null}
                <div className="grid gap-3">
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-3">
                    <span className="grid h-9 w-9 place-items-center border border-orange-100 bg-orange-50 text-orange-500">
                        <Flame aria-hidden="true" className="h-5 w-5" />
                      </span>
                    {isSidebarExpanded ? (
                        <span className="grid min-w-0">
                        <span className="text-xs font-semibold text-slate-500">当前阶段</span>
                        <span className="text-lg font-extrabold leading-tight text-text">{sessionStateLabels[learningSession.state] ?? learningSession.state}</span>
                      </span>
                    ) : null}
                    </div>
                  {isSidebarExpanded && learningSession.nextAction ? (
                      <span className="border border-orange-100 bg-orange-50 px-2 py-1 text-[11px] font-bold text-orange-600">{sidebarTagMap[learningSession.nextAction] ?? '学习中'}</span>
                  ) : null}
                  </div>
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex min-w-0 items-center gap-3">
                    <span className="grid h-9 w-9 place-items-center border border-cyan-100 bg-cyan-50 text-cyan-500">
                        <Target aria-hidden="true" className="h-5 w-5" />
                      </span>
                    {isSidebarExpanded ? (
                        <span className="grid min-w-0">
                        <span className="text-xs font-semibold text-slate-500">目标科目</span>
                        <span className="text-lg font-extrabold leading-tight text-text">408</span>
                      </span>
                    ) : null}
                    </div>
                  {isSidebarExpanded ? (
                      <span className="border border-cyan-100 bg-cyan-50 px-2 py-1 text-[11px] font-bold text-cyan-600">数据结构</span>
                  ) : null}
                  </div>
                </div>
              </section>
          ) : null}
        </aside>

        <main className={cn(contentClass, isWideWorkspaceRoute && wideContentClass)}>
          {renderRoute(route, {
            currentUser,
            learningSession,
            onIdentityEstablished: handleIdentityEstablished,
            onSessionUpdated: setLearningSession,
            onSignOut: handleSignOut,
          })}
        </main>
      </div>
    </div>
  );
}
