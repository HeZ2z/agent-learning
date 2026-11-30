import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ResourceStudioPanel } from './ResourceStudioPanel';
import { ResourceStudioVersionView } from './ResourceStudioVersionView';
import type { KnowledgeStructureContent, ResourceStudioVersion, ResourceStudioView } from '../lib/types';

beforeEach(() => {
  window.location.hash = '';
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

const baseStudioView: ResourceStudioView = {
  nodeId: 'node-1',
  items: [
    {
      type: 'knowledge_structure',
      status: 'not_generated',
      recommended: false,
      currentVersion: null,
      versionCount: 0,
    },
    {
      type: 'review_outline',
      status: 'not_generated',
      recommended: false,
      currentVersion: null,
      versionCount: 0,
    },
  ],
};

const studioViewWithKSVersion: ResourceStudioView = {
  nodeId: 'node-1',
  items: [
    {
      type: 'knowledge_structure',
      status: 'ready',
      recommended: false,
      currentVersion: null,
      versionCount: 1,
    },
  ],
};

function mockFetchByVersionList(
  items: unknown[] = [],
  postResponse: (() => Promise<ReturnType<typeof jsonResponse>>) | null = null,
) {
  return vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => {
    const urlStr = typeof _input === 'string' ? _input : _input instanceof URL ? _input.pathname : _input.url;
    // Version list endpoint
    if (urlStr.includes('/versions') && (_init?.method === undefined || _init?.method === 'GET')) {
      return jsonResponse({
        items,
        total: items.length,
        limit: 50,
        offset: 0,
      });
    }
    // Generation endpoint
    if (urlStr.includes('/versions') && _init?.method === 'POST') {
      if (postResponse) return postResponse();
      return jsonResponse({
        agentRunId: 'run-1',
        status: 'accepted',
        eventsUrl: '/api/v1/agent-runs/run-1/events',
      });
    }
    return jsonResponse({ items: [], total: 0 });
  });
}

describe('ResourceStudioPanel — knowledge_structure', () => {
  it('renders the knowledge_structure entry card with "新建" label', async () => {
    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={baseStudioView}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('知识结构视图')).toBeInTheDocument();
      expect(screen.getByLabelText('知识结构视图 — 新建')).toBeInTheDocument();
    });
  });

  it('opens generation dialog when knowledge_structure entry is clicked', async () => {
    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={baseStudioView}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    fireEvent.click(screen.getByLabelText('知识结构视图 — 新建'));

    await waitFor(() => {
      expect(screen.getByText('新建资源')).toBeInTheDocument();
    });
    // Dialog title + entry button both say "知识结构视图"
    expect(screen.getAllByText('知识结构视图').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByPlaceholderText(/生成适合图形展示的思维导图/)).toBeInTheDocument();
  });

  it('allows filling title and prompt in the generation dialog', async () => {
    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={baseStudioView}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    fireEvent.click(screen.getByLabelText('知识结构视图 — 新建'));

    await waitFor(() => {
      expect(screen.getByText('新建资源')).toBeInTheDocument();
    });

    const titleInput = screen.getByPlaceholderText('留空则由学习向导根据提示词命名');
    const promptInput = screen.getByPlaceholderText(/生成适合图形展示的思维导图/);

    fireEvent.change(titleInput, { target: { value: '我的知识结构' } });
    fireEvent.change(promptInput, { target: { value: '自定义提示词' } });

    expect(titleInput).toHaveValue('我的知识结构');
    expect(promptInput).toHaveValue('自定义提示词');
  });

  it('submits generation request, closes the dialog, and shows a generating placeholder', async () => {
    const fetchMock = mockFetchByVersionList([], async () => new Promise(() => {}));
    vi.stubGlobal('fetch', fetchMock);

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={baseStudioView}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    fireEvent.click(screen.getByLabelText('知识结构视图 — 新建'));

    await waitFor(() => {
      expect(screen.getByText('新建资源')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: '生成' }));

    await waitFor(() => {
      expect(screen.queryByText('新建资源')).not.toBeInTheDocument();
      expect(screen.getByText(/知识结构视图.*正在生成/)).toBeInTheDocument();
    });
    const generationCall = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST');
    expect(generationCall).toBeTruthy();
    expect(JSON.parse(String(generationCall?.[1]?.body))).toMatchObject({
      prompt: expect.stringContaining('生成适合图形展示的思维导图'),
    });
  });

  it('keeps a failed placeholder row with retry when generation fails', async () => {
    const fetchMock = vi.fn(async (_input: string | URL | Request, _init?: RequestInit) => {
      const urlStr = typeof _input === 'string' ? _input : _input instanceof URL ? _input.pathname : _input.url;
      if (urlStr.includes('/versions') && (_init?.method === undefined || _init?.method === 'GET')) {
        return jsonResponse({ items: [], total: 0, limit: 50, offset: 0 });
      }
      if (urlStr.includes('/versions') && _init?.method === 'POST') {
        return jsonResponse({ message: '生成失败' }, 500);
      }
      return jsonResponse({ items: [], total: 0 });
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={baseStudioView}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    fireEvent.click(screen.getByLabelText('知识结构视图 — 新建'));
    await waitFor(() => {
      expect(screen.getByText('新建资源')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: '生成' }));

    await waitFor(() => {
      expect(screen.getByText('知识结构视图生成失败')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument();
    });
  });

  it('deduplicates knowledge_structure versions by versionId', async () => {
    const ksVersion: ResourceStudioVersion = {
      versionId: 'ks-v1',
      type: 'knowledge_structure',
      version: 1,
      status: 'ready',
      title: '二叉树知识结构',
      content: { focusNodeId: 'node-1', nodes: [], edges: [] },
      citations: [],
      createdAt: '2025-01-01T00:00:00Z',
    };
    vi.stubGlobal('fetch', mockFetchByVersionList([ksVersion, ksVersion]));

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={studioViewWithKSVersion}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('二叉树知识结构')).toBeInTheDocument();
    });
    expect(screen.getAllByText('二叉树知识结构')).toHaveLength(1);
  });

  it('shows version operations menu for knowledge_structure versions', async () => {
    const ksVersion: ResourceStudioVersion = {
      versionId: 'ks-v1',
      type: 'knowledge_structure',
      version: 1,
      status: 'ready',
      title: '二叉树知识结构',
      content: { focusNodeId: 'node-1', nodes: [], edges: [] },
      citations: [],
      createdAt: '2025-01-01T00:00:00Z',
    };
    vi.stubGlobal('fetch', mockFetchByVersionList([ksVersion]));

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={studioViewWithKSVersion}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    // Wait for versions to load
    await waitFor(() => {
      expect(screen.getByText('二叉树知识结构')).toBeInTheDocument();
    });

    // Version operations menu button should exist
    const menuButton = screen.getByLabelText('资源操作');
    expect(menuButton).toBeInTheDocument();

    // Open the menu
    fireEvent.click(menuButton);

    await waitFor(() => {
      expect(screen.getByText('重命名')).toBeInTheDocument();
      expect(screen.getByText('删除')).toBeInTheDocument();
    });
  });

  it('allows opening rename dialog for a knowledge_structure version', async () => {
    const ksVersion: ResourceStudioVersion = {
      versionId: 'ks-v1',
      type: 'knowledge_structure',
      version: 1,
      status: 'ready',
      title: '二叉树知识结构',
      content: { focusNodeId: 'node-1', nodes: [], edges: [] },
      citations: [],
      createdAt: '2025-01-01T00:00:00Z',
    };
    vi.stubGlobal('fetch', mockFetchByVersionList([ksVersion]));

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={studioViewWithKSVersion}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    // Wait for versions to load
    await waitFor(() => {
      expect(screen.getByText('二叉树知识结构')).toBeInTheDocument();
    });

    // Open menu and click rename
    fireEvent.click(screen.getByLabelText('资源操作'));
    await waitFor(() => {
      expect(screen.getByText('重命名')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('重命名'));

    // Rename dialog should appear
    await waitFor(() => {
      expect(screen.getByDisplayValue('二叉树知识结构')).toBeInTheDocument();
    });
  });

  it('allows opening delete confirmation for a knowledge_structure version', async () => {
    const ksVersion = {
      versionId: 'ks-v1',
      type: 'knowledge_structure',
      version: 1,
      status: 'ready',
      title: '二叉树知识结构',
      content: { focusNodeId: 'node-1', nodes: [], edges: [] },
      citations: [],
      createdAt: '2025-01-01T00:00:00Z',
    };
    vi.stubGlobal('fetch', mockFetchByVersionList([ksVersion]));

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={studioViewWithKSVersion}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    // Wait for versions to load
    await waitFor(() => {
      expect(screen.getByText('二叉树知识结构')).toBeInTheDocument();
    });

    // Open menu and click delete
    fireEvent.click(screen.getByLabelText('资源操作'));
    await waitFor(() => {
      expect(screen.getByText('删除')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('删除'));

    // Delete confirmation dialog should appear
    await waitFor(() => {
      expect(screen.getByText(/确定删除/)).toBeInTheDocument();
    });
  });

  it('opens knowledge_structure version details when clicking the version row', async () => {
    const ksVersion = {
      versionId: 'ks-v1',
      type: 'knowledge_structure',
      version: 1,
      status: 'ready',
      title: '二叉树知识结构',
      content: { focusNodeId: 'node-1', nodes: [], edges: [] },
      citations: [],
      createdAt: '2025-01-01T00:00:00Z',
    };
    vi.stubGlobal('fetch', mockFetchByVersionList([ksVersion]));

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={studioViewWithKSVersion}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    // Wait for versions to load
    await waitFor(() => {
      expect(screen.getByText('二叉树知识结构')).toBeInTheDocument();
    });

    // Click the version title to open details
    fireEvent.click(screen.getByText('二叉树知识结构'));

    await waitFor(() => {
      // Should show the version view with the title and back button
      expect(screen.getByText('返回工作台')).toBeInTheDocument();
    });
  });

  it('fullscreen button on a historical version passes that version content to callback', async () => {
    const historicalContent: KnowledgeStructureContent = {
      focusNodeId: 'node-1',
      nodes: [{ id: 'h1', label: '历史节点', kind: 'current_node', module: 'test', knowledgeNodeRefs: [] }],
      edges: [],
    };
    const ksVersion = {
      versionId: 'ks-v2',
      type: 'knowledge_structure',
      version: 2,
      status: 'ready',
      title: '历史版本',
      content: historicalContent as unknown as Record<string, unknown>,
      citations: [],
      generationSource: 'llm',
      createdAt: '2025-06-01T00:00:00Z',
    };
    vi.stubGlobal('fetch', mockFetchByVersionList([ksVersion]));

    const onFullscreen = vi.fn();

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={studioViewWithKSVersion}
        loading={false}
        error={null}
        onReload={async () => {}}
        onOpenKnowledgeFullscreen={onFullscreen}
      />,
    );

    // Wait for versions to load and open the version detail
    await waitFor(() => {
      expect(screen.getByText('历史版本')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('历史版本'));
    await waitFor(() => {
      expect(screen.getByText('返回工作台')).toBeInTheDocument();
    });

    // Click fullscreen button — it should pass the historical version's content
    const fsButton = screen.getByLabelText('全屏查看知识结构');
    fireEvent.click(fsButton);

    expect(onFullscreen).toHaveBeenCalledTimes(1);
    expect(onFullscreen).toHaveBeenCalledWith(historicalContent);
  });

  it('real persisted knowledge_structure version (with generationSource) shows feedback', async () => {
    const ksVersion = {
      versionId: 'ks-v1',
      type: 'knowledge_structure',
      version: 1,
      status: 'ready',
      title: '真实版本',
      content: { focusNodeId: 'node-1', nodes: [], edges: [] },
      citations: [],
      generationSource: 'llm',
      createdAt: '2025-01-01T00:00:00Z',
    };
    vi.stubGlobal('fetch', mockFetchByVersionList([ksVersion]));

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={studioViewWithKSVersion}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    // Open the version detail
    await waitFor(() => {
      expect(screen.getByText('真实版本')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('真实版本'));

    await waitFor(() => {
      expect(screen.getByText('返回工作台')).toBeInTheDocument();
    });

    // Feedback section should be visible for a real persisted version
    expect(screen.getByText('资源反馈')).toBeInTheDocument();
    expect(screen.getByText('有帮助')).toBeInTheDocument();
    expect(screen.getByText('提交反馈')).toBeInTheDocument();
  });

  it('baseline synthetic knowledge_structure version hides feedback', async () => {
    const ksVersion: ResourceStudioVersion = {
      versionId: 'ks-synthetic',
      type: 'knowledge_structure',
      version: 1,
      status: 'ready',
      title: '合成版本',
      content: { focusNodeId: 'node-1', nodes: [], edges: [] },
      citations: [],
      generationSource: 'deterministic',
      createdAt: '2025-01-01T00:00:00Z',
    };

    render(
      <ResourceStudioVersionView
        item={{
          type: 'knowledge_structure',
          status: 'not_generated',
          recommended: true,
          currentVersion: ksVersion,
          versionCount: 0,
        }}
        version={ksVersion}
        sessionId="s1"
        nodeId="node-1"
      />,
    );

    // Feedback section should NOT be visible for baseline/synthetic versions
    expect(screen.getByText('合成版本')).toBeInTheDocument();
    expect(screen.queryByText('资源反馈')).not.toBeInTheDocument();
    expect(screen.queryByText('提交反馈')).not.toBeInTheDocument();
  });

  it('version with generationSource "deterministic" still shows feedback', async () => {
    const ksVersion = {
      versionId: 'ks-det',
      type: 'knowledge_structure',
      version: 1,
      status: 'ready',
      title: '确定性生成版本',
      content: { focusNodeId: 'node-1', nodes: [], edges: [] },
      citations: [],
      generationSource: 'deterministic',
      createdAt: '2025-01-01T00:00:00Z',
    };
    vi.stubGlobal('fetch', mockFetchByVersionList([ksVersion]));

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={studioViewWithKSVersion}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    // Open the version detail
    await waitFor(() => {
      expect(screen.getByText('确定性生成版本')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('确定性生成版本'));

    await waitFor(() => {
      expect(screen.getByText('返回工作台')).toBeInTheDocument();
    });

    // Feedback should be shown for "deterministic" generationSource
    expect(screen.getByText('资源反馈')).toBeInTheDocument();
  });

  it('review_outline version always shows feedback regardless of generationSource', async () => {
    const roVersion = {
      versionId: 'ro-v1',
      type: 'review_outline',
      version: 1,
      status: 'ready',
      title: '复习提纲',
      content: { sections: [{ heading: '第一节', body: '内容' }] },
      citations: [],
      createdAt: '2025-01-01T00:00:00Z',
    };
    vi.stubGlobal('fetch', mockFetchByVersionList([roVersion]));

    const studioView: ResourceStudioView = {
      nodeId: 'node-1',
      items: [{
        type: 'review_outline',
        status: 'ready',
        recommended: false,
        currentVersion: null,
        versionCount: 1,
      }],
    };

    render(
      <ResourceStudioPanel
        sessionId="s1"
        nodeId="node-1"
        studioView={studioView}
        loading={false}
        error={null}
        onReload={async () => {}}
      />,
    );

    await waitFor(() => {
      // Entry button + version row both contain "复习提纲"; ensure at least the version row loaded
      expect(screen.getAllByText('复习提纲').length).toBeGreaterThanOrEqual(2);
    });
    // Click the version row's h5 title (inside article > button > h5)
    const h5s = screen.getAllByText('复习提纲');
    const versionRowTitle = h5s.find((el) => el.tagName === 'H5');
    expect(versionRowTitle).toBeTruthy();
    fireEvent.click(versionRowTitle!);

    await waitFor(() => {
      expect(screen.getByText('返回工作台')).toBeInTheDocument();
    });

    // Non-knowledge_structure types always show feedback
    expect(screen.getByText('资源反馈')).toBeInTheDocument();
  });
});
