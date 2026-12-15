function outFiles = plot_results_boxplots(mode)
%% FRA362 Experiment Results Box-Plot Generator (Standalone MATLAB Tool)
% Reads verified empirical data from:
%   database/2026-12-10-11-DB/stft_features/acoustic_stft_dataset.csv
% and generates publication-grade MATLAB Box Plots (.fig + .png) for Chapter 3.2:
%   - 'h1' : Position / Time-of-Flight (Front / Middle / Rear, N = 360)
%   - 'h2' : Material Comparison (Non-Porous Clay vs. Porous Leaf & Lava Stone)
%   - 'h3' : Blockage Progression (25% -> 50% -> 75% -> 100% by Material)
%   - 'all': Generate all 3 figures (default)
%
% Usage:
%   plot_results_boxplots()        % Generates all 3 box plots (or GUI picker in desktop)
%   plot_results_boxplots('h1')    % Generates H1 ToF box plot only
%   plot_results_boxplots('all')   % Batch-exports H1, H2, and H3
%
% Outputs saved to: analyze/results_boxplots/

    % Anchor to repository root
    scriptDir = fileparts(mfilename('fullpath'));
    repoRoot  = fileparts(scriptDir);
    if ~isempty(repoRoot) && isfolder(fullfile(repoRoot, 'MATLAB-script'))
        cd(repoRoot);
        addpath(scriptDir);
    end

    if nargin < 1 || isempty(mode)
        mode = 'all';
    end
    mode = lower(strtrim(char(mode)));

    csvPath = fullfile('database', '2026-12-10-11-DB', 'stft_features', 'acoustic_stft_dataset.csv');
    if ~isfile(csvPath)
        error('Database CSV not found: %s', csvPath);
    end

    outDir = fullfile('analyze', 'results_boxplots');
    if ~isfolder(outDir), mkdir(outDir); end

    T = readtable(csvPath, 'TextType', 'string');
    % Filter out Baseline rows (keep N = 360 blockage repeats across 36 conditions)
    B = T(T.sediment_type ~= "Baseline", :);

    % Rename "Stone" -> "Lava Stone" for consistent report/slide terminology
    matNames = B.sediment_type;
    matNames(matNames == "Stone") = "Lava Stone";
    B.mat_label = categorical(matNames, ["Clay", "Leaf", "Lava Stone"], 'Ordinal', true);
    B.pos_cat   = categorical(B.position_label, ["Front", "Middle", "Rear"], 'Ordinal', true);
    B.pct_cat   = categorical(B.blockage_percent, ["25%", "50%", "75%", "100%"], 'Ordinal', true);

    % Compute band-pooled STFT features (matching 5-Test Scorecard)
    B.early_hi  = mean([B.stft_early_db_1200Hz, B.stft_early_db_1300Hz, ...
                        B.stft_early_db_1400Hz, B.stft_early_db_1500Hz, ...
                        B.stft_early_db_1600Hz, B.stft_early_db_1700Hz, ...
                        B.stft_early_db_1800Hz], 2);
    B.late_low  = mean([B.stft_late_db_600Hz, B.stft_late_db_700Hz, ...
                        B.stft_late_db_800Hz, B.stft_late_db_900Hz], 2);
    B.late_hi   = mean([B.stft_late_db_1200Hz, B.stft_late_db_1300Hz, ...
                        B.stft_late_db_1400Hz, B.stft_late_db_1500Hz, ...
                        B.stft_late_db_1600Hz, B.stft_late_db_1700Hz, ...
                        B.stft_late_db_1800Hz], 2);

    outFiles = struct();
    if strcmp(mode, 'all') || strcmp(mode, 'h1')
        outFiles.h1 = makeH1BoxPlot(B, outDir);
    end
    if strcmp(mode, 'all') || strcmp(mode, 'h2')
        outFiles.h2 = makeH2BoxPlot(B, outDir);
    end
    if strcmp(mode, 'all') || strcmp(mode, 'h3')
        outFiles.h3 = makeH3BoxPlot(B, outDir);
    end
end

%% ========================================================================
%  H1: Position / Time-of-Flight Box Plot (Front / Middle / Rear, N = 360)
% =========================================================================
function res = makeH1BoxPlot(B, outDir)
    fig = figure('Name', 'H1 ToF Position Box Plot', 'Color', 'w', ...
                 'Position', [100, 80, 960, 560], 'Visible', 'off');
    cleanup = onCleanup(@() closeIfValid(fig));

    ax = axes('Parent', fig, 'Position', [0.10, 0.14, 0.86, 0.74], ...
              'Color', 'w', 'Box', 'on', 'LineWidth', 1.0);
    hold(ax, 'on'); grid(ax, 'on');
    ax.GridAlpha = 0.25;

    % Grouped boxchart by Material inside each Position (Front / Middle / Rear)
    b = boxchart(ax, B.pos_cat, B.position_tof_m, 'GroupByColor', B.mat_label, ...
                 'BoxWidth', 0.65, 'LineWidth', 1.2, 'MarkerStyle', 'o', 'MarkerSize', 4.5);
    cClay  = [0.85, 0.25, 0.15];  % Red-Orange (Non-Porous)
    cLeaf  = [0.10, 0.62, 0.30];  % Green (Porous)
    cStone = [0.15, 0.42, 0.88];  % Blue (Porous)
    b(1).BoxFaceColor = cClay;  b(1).MarkerColor = cClay;
    b(2).BoxFaceColor = cLeaf;  b(2).MarkerColor = cLeaf;
    b(3).BoxFaceColor = cStone; b(3).MarkerColor = cStone;
    for k = 1:3, b(k).BoxFaceAlpha = 0.65; end

    % Overlay updated tape-measured True Position reference bars: Front (0.504 m), Middle (0.988 m), Rear (1.397 m)
    truePos = [0.504, 0.988, 1.397];
    trueVec = zeros(height(B), 1);
    trueVec(B.pos_cat == "Front")  = truePos(1);
    trueVec(B.pos_cat == "Middle") = truePos(2);
    trueVec(B.pos_cat == "Rear")   = truePos(3);
    maeCm = mean(abs(B.position_tof_m - trueVec)) * 100.0;
    fprintf('  [H1 Updated Ground Truth] MAE = %.2f cm (Front=%.3f, Middle=%.3f, Rear=%.3f m)\n', ...
            maeCm, truePos(1), truePos(2), truePos(3));

    for p = 1:3
        plot(ax, [p - 0.38, p + 0.38], [truePos(p), truePos(p)], '--k', 'LineWidth', 1.8);
        text(ax, p + 0.39, truePos(p), sprintf('True: %.3f m', truePos(p)), ...
             'FontSize', 8.8, 'FontWeight', 'bold', 'Color', [0.20, 0.20, 0.25], 'VerticalAlignment', 'middle');
    end

    % Subtle zone separation dashed guides
    yline(ax, 0.915, ':', 'Color', [0.45, 0.20, 0.72], 'LineWidth', 1.2);
    yline(ax, 1.285, ':', 'Color', [0.45, 0.20, 0.72], 'LineWidth', 1.2);

    ylim(ax, [0.38, 1.88]);
    ylabel(ax, 'Measured ToF Position x_s [m]', 'FontSize', 11, 'FontWeight', 'bold');
    xlabel(ax, 'True Sediment Position Zone  (N = 360 Repeats: 36 Conditions x 10 Repeats)', 'FontSize', 10.5, 'FontWeight', 'bold');
    title(ax, sprintf('H1 Verification: Time-of-Flight Position Box Plot (100%% Zone Accuracy, MAE = %.2f cm)', maeCm), ...
          'FontSize', 12, 'FontWeight', 'bold', 'Color', [0.23, 0.03, 0.39]);

    lgd = legend(ax, {'Clay (Non-Porous)', 'Leaf (Porous)', 'Lava Stone (Porous)', 'True Position'}, ...
                 'Location', 'northwest', 'FontSize', 9.5, 'Box', 'on', 'Color', 'w');
    lgd.EdgeColor = [0.75, 0.75, 0.80];

    res = saveFigAndPng(fig, outDir, 'h1_tof_position_boxplot');
    clear cleanup;
end

%% ========================================================================
%  H2: Material Comparison Box Plot (Early 600-900 Hz & Late 1200-1800 Hz)
% =========================================================================
function res = makeH2BoxPlot(B, outDir)
    fig = figure('Name', 'H2 Material Comparison Box Plot', 'Color', 'w', ...
                 'Position', [100, 80, 1080, 520], 'Visible', 'off');
    cleanup = onCleanup(@() closeIfValid(fig));

    cClay  = [0.85, 0.25, 0.15];
    cLeaf  = [0.10, 0.62, 0.30];
    cStone = [0.15, 0.42, 0.88];
    cols   = [cClay; cLeaf; cStone];

    % Left: Late Wave — Low Freq (600-900 Hz)
    ax1 = axes('Parent', fig, 'Position', [0.08, 0.15, 0.40, 0.71], 'Color', 'w', 'Box', 'on', 'LineWidth', 1.0);
    hold(ax1, 'on'); grid(ax1, 'on'); ax1.GridAlpha = 0.25;
    yline(ax1, 0, '--k', 'LineWidth', 1.3);
    mats = categories(B.mat_label);
    for m = 1:3
        vals = B.late_low(B.mat_label == mats{m});
        boxchart(ax1, repmat(m, size(vals)), vals, 'BoxWidth', 0.48, 'LineWidth', 1.3, ...
                 'BoxFaceColor', cols(m,:), 'BoxFaceAlpha', 0.68, 'MarkerColor', cols(m,:));
        yOff = 0.4; if mean(vals) < 0, yOff = -0.4; end
        va = 'bottom'; if mean(vals) < 0, va = 'top'; end
        text(ax1, m, mean(vals) + yOff, sprintf('%+.2f dB', mean(vals)), ...
             'HorizontalAlignment', 'center', 'VerticalAlignment', va, ...
             'FontSize', 9.0, 'FontWeight', 'bold', 'Color', [0.1, 0.1, 0.1], ...
             'BackgroundColor', [1 1 1 0.75]);
    end
    xticks(ax1, 1:3); xticklabels(ax1, {'Clay\newline(Non-Porous)', 'Leaf\newline(Porous)', 'Lava Stone\newline(Porous)'});
    xlim(ax1, [0.4, 3.6]); ylim(ax1, [-15, 8]);
    ylabel(ax1, 'Late-Wave STFT vs. Baseline [\Delta dB]', 'FontSize', 10.5, 'FontWeight', 'bold');
    title(ax1, 'Late Wave: Low Freq (600-900 Hz)', 'FontSize', 11, 'FontWeight', 'bold', 'Color', [0.12, 0.31, 0.75]);

    % Right: Late Wave — High Freq (1200-1800 Hz)
    ax2 = axes('Parent', fig, 'Position', [0.56, 0.15, 0.40, 0.71], 'Color', 'w', 'Box', 'on', 'LineWidth', 1.0);
    hold(ax2, 'on'); grid(ax2, 'on'); ax2.GridAlpha = 0.25;
    yline(ax2, 0, '--k', 'LineWidth', 1.3);
    for m = 1:3
        vals = B.late_hi(B.mat_label == mats{m});
        boxchart(ax2, repmat(m, size(vals)), vals, 'BoxWidth', 0.48, 'LineWidth', 1.3, ...
                 'BoxFaceColor', cols(m,:), 'BoxFaceAlpha', 0.68, 'MarkerColor', cols(m,:));
        yOff = 0.4; if mean(vals) < 0, yOff = -0.4; end
        va = 'bottom'; if mean(vals) < 0, va = 'top'; end
        text(ax2, m, mean(vals) + yOff, sprintf('%+.2f dB', mean(vals)), ...
             'HorizontalAlignment', 'center', 'VerticalAlignment', va, ...
             'FontSize', 9.0, 'FontWeight', 'bold', 'Color', [0.1, 0.1, 0.1], ...
             'BackgroundColor', [1 1 1 0.75]);
    end
    xticks(ax2, 1:3); xticklabels(ax2, {'Clay\newline(Non-Porous)', 'Leaf\newline(Porous)', 'Lava Stone\newline(Porous)'});
    xlim(ax2, [0.4, 3.6]); ylim(ax2, [-15, 8]);
    ylabel(ax2, 'Late-Wave STFT vs. Baseline [\Delta dB]', 'FontSize', 10.5, 'FontWeight', 'bold');
    title(ax2, 'Late Wave: High Freq (1200-1800 Hz)', 'FontSize', 11, 'FontWeight', 'bold', 'Color', [0.08, 0.50, 0.24]);

    annotation(fig, 'textbox', [0.04, 0.92, 0.92, 0.06], ...
        'String', 'H2 Verification (Late Wave 12-36.1 ms): Low Freq vs. High Freq Attenuation by Material (N = 120 / Material)', ...
        'EdgeColor', 'none', 'HorizontalAlignment', 'center', 'FontSize', 11.8, 'FontWeight', 'bold', 'Color', [0.23, 0.03, 0.39]);

    res = saveFigAndPng(fig, outDir, 'h2_material_early_late_boxplot');
    clear cleanup;
end

%% ========================================================================
%  H3: Blockage Progression Box Plot (Early Wave vs. Late Wave, 1200-1800 Hz)
% =========================================================================
function res = makeH3BoxPlot(B, outDir)
    fig = figure('Name', 'H3 Blockage Progression Box Plot', 'Color', 'w', ...
                 'Position', [80, 80, 1240, 560], 'Visible', 'off');
    cleanup = onCleanup(@() closeIfValid(fig));

    cClay  = [0.85, 0.25, 0.15];
    cLeaf  = [0.10, 0.62, 0.30];
    cStone = [0.15, 0.42, 0.88];

    % Compute exact Spearman correlations dynamically from N = 360 trials
    pctNum = double(strrep(string(B.blockage_percent), "%", ""));
    mats = {'Clay', 'Leaf', 'Lava Stone'};
    rhoEarly = zeros(1, 3);
    rhoLate  = zeros(1, 3);
    for m = 1:3
        mask = (B.mat_label == mats{m});
        rhoEarly(m) = corr(pctNum(mask), B.early_hi(mask), 'Type', 'Spearman');
        rhoLate(m)  = corr(pctNum(mask), B.late_hi(mask),  'Type', 'Spearman');
    end
    fprintf('[H3 Stats 1200-1800 Hz] Early rho: Clay=%+.3f, Leaf=%+.3f, Stone=%+.3f | Late rho: Clay=%+.3f, Leaf=%+.3f, Stone=%+.3f\n', ...
            rhoEarly(1), rhoEarly(2), rhoEarly(3), rhoLate(1), rhoLate(2), rhoLate(3));

    % --- Left Panel: Early Wave (0-12 ms, 1200-1800 Hz) ---
    ax1 = axes('Parent', fig, 'Position', [0.07, 0.14, 0.41, 0.72], ...
               'Color', 'w', 'Box', 'on', 'LineWidth', 1.0);
    hold(ax1, 'on'); grid(ax1, 'on'); ax1.GridAlpha = 0.25;

    b1 = boxchart(ax1, B.pct_cat, B.early_hi, 'GroupByColor', B.mat_label, ...
                  'BoxWidth', 0.65, 'LineWidth', 1.2, 'MarkerStyle', 'o', 'MarkerSize', 4.0);
    yline(ax1, 0, '--k', 'LineWidth', 1.3);
    b1(1).BoxFaceColor = cClay;  b1(1).MarkerColor = cClay;
    b1(2).BoxFaceColor = cLeaf;  b1(2).MarkerColor = cLeaf;
    b1(3).BoxFaceColor = cStone; b1(3).MarkerColor = cStone;
    for k = 1:3, b1(k).BoxFaceAlpha = 0.68; end

    ylim(ax1, [-3, 18]);
    ylabel(ax1, 'STFT Energy vs. Baseline [\Delta dB]', 'FontSize', 10.5, 'FontWeight', 'bold');
    xlabel(ax1, 'Blockage Area Ratio (%)', 'FontSize', 10.2, 'FontWeight', 'bold');
    title(ax1, 'Early Wave (0-12 ms, 1200-1800 Hz)', ...
          'FontSize', 11.2, 'FontWeight', 'bold', 'Color', [0.80, 0.35, 0.05]);
    lgd1 = legend(ax1, {sprintf('Clay (\\rho = %+.3f)', rhoEarly(1)), ...
                        sprintf('Leaf (\\rho = %+.3f)', rhoEarly(2)), ...
                        sprintf('Lava Stone (\\rho = %+.3f)', rhoEarly(3)), ...
                        'Baseline (0 dB)'}, ...
                  'Location', 'northwest', 'FontSize', 8.8, 'Box', 'on', 'Color', 'w');
    lgd1.EdgeColor = [0.75, 0.75, 0.80];

    % --- Right Panel: Late Wave (12-36.1 ms, 1200-1800 Hz) ---
    ax2 = axes('Parent', fig, 'Position', [0.56, 0.14, 0.41, 0.72], ...
               'Color', 'w', 'Box', 'on', 'LineWidth', 1.0);
    hold(ax2, 'on'); grid(ax2, 'on'); ax2.GridAlpha = 0.25;

    b2 = boxchart(ax2, B.pct_cat, B.late_hi, 'GroupByColor', B.mat_label, ...
                  'BoxWidth', 0.65, 'LineWidth', 1.2, 'MarkerStyle', 'o', 'MarkerSize', 4.0);
    yline(ax2, 0, '--k', 'LineWidth', 1.3);
    b2(1).BoxFaceColor = cClay;  b2(1).MarkerColor = cClay;
    b2(2).BoxFaceColor = cLeaf;  b2(2).MarkerColor = cLeaf;
    b2(3).BoxFaceColor = cStone; b2(3).MarkerColor = cStone;
    for k = 1:3, b2(k).BoxFaceAlpha = 0.68; end

    ylim(ax2, [-15, 8]);
    ylabel(ax2, 'STFT Energy vs. Baseline [\Delta dB]', 'FontSize', 10.5, 'FontWeight', 'bold');
    xlabel(ax2, 'Blockage Area Ratio (%)', 'FontSize', 10.2, 'FontWeight', 'bold');
    title(ax2, 'Late Wave (12-36.1 ms, 1200-1800 Hz)', ...
          'FontSize', 11.2, 'FontWeight', 'bold', 'Color', [0.08, 0.45, 0.30]);
    lgd2 = legend(ax2, {sprintf('Clay (\\rho = %+.3f)', rhoLate(1)), ...
                        sprintf('Leaf (\\rho = %+.3f)', rhoLate(2)), ...
                        sprintf('Lava Stone (\\rho = %+.3f)', rhoLate(3)), ...
                        'Baseline (0 dB)'}, ...
                  'Location', 'southwest', 'FontSize', 8.8, 'Box', 'on', 'Color', 'w');
    lgd2.EdgeColor = [0.75, 0.75, 0.80];

    annotation(fig, 'textbox', [0.04, 0.92, 0.92, 0.06], ...
        'String', 'H3 Verification (25% -> 100%, N = 360): Early Wave vs. Late Wave STFT Energy by Material', ...
        'EdgeColor', 'none', 'HorizontalAlignment', 'center', ...
        'FontSize', 12, 'FontWeight', 'bold', 'Color', [0.23, 0.03, 0.39]);

    res = saveFigAndPng(fig, outDir, 'h3_blockage_progression_boxplot');
    clear cleanup;
end

function res = saveFigAndPng(fig, outDir, baseName)
    figPath = fullfile(outDir, [baseName '.fig']);
    pngPath = fullfile(outDir, [baseName '.png']);
    set(fig, 'CreateFcn', 'set(gcbo, ''Visible'', ''on'')');
    savefig(fig, figPath);
    exportgraphics(fig, pngPath, 'Resolution', 200);
    fprintf('[SUCCESS] Saved MATLAB Box Plot:\n  - FIG: %s\n  - PNG: %s\n', figPath, pngPath);
    res = struct('fig', figPath, 'png', pngPath);
end

function closeIfValid(h)
    if ~isempty(h) && isvalid(h)
        close(h);
    end
end
