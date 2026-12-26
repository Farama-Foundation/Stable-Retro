#include "SearchResultsModel.h"

#include <QFontDatabase>

#include <algorithm>

using namespace Retro;

// Qt 5 allocates vertical header sections even when the header is hidden.
static constexpr size_t pageSize = 4096;

int SearchResultsModel::rowCount(const QModelIndex&) const {
	const size_t count = m_search ? m_search->numResults() : 0;
	const size_t start = (m_page - 1) * pageSize;
	return count > start ? std::min(pageSize, count - start) : 0;
}

int SearchResultsModel::pageCount() const {
	return m_search && m_search->numResults() ? 1 + (m_search->numResults() - 1) / pageSize : 1;
}

void SearchResultsModel::setPage(int page) {
	if (page != m_page && page > 0 && page <= pageCount()) {
		beginResetModel();
		m_page = page;
		endResetModel();
	}
}

TypedSearchResult SearchResultsModel::resultAt(int row) const {
	return m_search->resultAt((m_page - 1) * pageSize + row);
}

int SearchResultsModel::columnCount(const QModelIndex&) const {
	return 3;
}

QVariant SearchResultsModel::headerData(int section, Qt::Orientation orientation, int role) const {
	if (orientation != Qt::Horizontal) {
		return QVariant();
	}
	if (role != Qt::DisplayRole) {
		return QVariant();
	}
	switch (section) {
	case 0:
		return tr("Value");
	case 1:
		return tr("Address");
	case 2:
		return tr("Type");
	default:
		return QVariant();
	}
}

QVariant SearchResultsModel::data(const QModelIndex& index, int role) const {
	if (role == Qt::TextAlignmentRole) {
		switch (index.column()) {
		case 2:
		default:
			return static_cast<int>(Qt::AlignLeading | Qt::AlignVCenter);
		case 0:
		case 1:
			return static_cast<int>(Qt::AlignTrailing | Qt::AlignVCenter);
		}
	}
	if (index.column() == 1 && role == Qt::FontRole) {
		QFont font(QFontDatabase::systemFont(QFontDatabase::FixedFont));
		font.setPointSizeF(QFont().pointSizeF());
		return font;
	}

	if (role != Qt::DisplayRole && role != Qt::EditRole) {
		return QVariant();
	}

	switch (index.column()) {
	case 0:
		return static_cast<qint64>(m_data->lookupValue(resultAt(index.row())));
	case 1:
		return QString::number(resultAt(index.row()).address, 16);
	case 2:
		return QString::fromLatin1(resultAt(index.row()).type.type);
	default:
		return QVariant();
	}
}

bool SearchResultsModel::setData(const QModelIndex& index, const QVariant& value, int role) {
	if (role != Qt::EditRole) {
		return false;
	}

	if (index.column() == 0) {
		m_data->lookupValue(resultAt(index.row())) = value.toLongLong();
		return true;
	}
	return false;
}

Qt::ItemFlags SearchResultsModel::flags(const QModelIndex& index) const {
	Qt::ItemFlags flags = QAbstractTableModel::flags(index);
	if (index.column() == 0) {
		flags |= Qt::ItemIsEditable;
	}
	return flags;
}

void SearchResultsModel::setDataBacking(Retro::GameData* data) {
	beginResetModel();
	m_data = data;
	refreshImpl();
	endResetModel();
}

void SearchResultsModel::setVariable(const QString& name) {
	beginResetModel();
	m_page = 1;
	m_variable = name;
	refreshImpl();
	endResetModel();
}

void SearchResultsModel::refresh() {
	beginResetModel();
	refreshImpl();
	endResetModel();
}

void SearchResultsModel::refreshValues() {
	// Keep the selection and any in-progress page edits during playback.
	if (m_data && m_search != m_data->getSearch(m_variable.toStdString())) {
		refresh();
	} else if (rowCount()) {
		emit dataChanged(index(0, 0), index(rowCount() - 1, 0));
	}
}

void SearchResultsModel::refreshImpl() {
	m_search = m_data ? m_data->getSearch(m_variable.toStdString()) : nullptr;
	m_page = std::min(m_page, pageCount());
}
